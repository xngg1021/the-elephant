"""Bounded checks on authored models, never a parser of legal consequences."""
from itertools import product
from xml.etree.ElementTree import Element, SubElement, tostring

import logos_engine as lg
from logos_engine import json_ast, l0_calculus, portable_receipts as receipts, upstream_dmn


def require(ok, why):
    if not ok:
        raise ValueError(why)


def table(total):
    root = Element("definitions", xmlns="https://www.omg.org/spec/DMN/20240513/MODEL/",
                   id="m", name="MITNC2d", namespace="urn:mitnc")
    choice = SubElement(root, "decision", id="cure", name="Cure")
    dt = SubElement(choice, "decisionTable", id="dt", hitPolicy="UNIQUE")
    parties = '"excluded","non_excluded"'
    intentions = '"unintentional","intentional"'
    notices = '"yes","no"'
    days = "[0..365]"
    for index, (name, values) in enumerate(zip(("party", "intent", "written_notice", "days"),
                                               (parties, intentions, notices, days)), 1):
        column = SubElement(dt, "input", id=f"i{index}")
        expr = SubElement(column, "inputExpression", typeRef="number" if index == 4 else "string")
        SubElement(expr, "text").text = name
        SubElement(SubElement(column, "inputValues"), "text").text = values
    SubElement(dt, "output", id="o1", name="status", typeRef="string")
    rows = [
        ('"excluded"', intentions, notices, days, "no_grant"),
        ('"non_excluded"', '"intentional"', notices, days, "terminated"),
        ('"non_excluded"', '"unintentional"', '"yes"', "[0..30]", "reinstated"),
    ]
    if total:
        # Route unmodelled events to a reviewer. This adds no new grant.
        rows += [('"non_excluded"', '"unintentional"', '"no"', days, "review"),
                 ('"non_excluded"', '"unintentional"', '"yes"', "(30..365]", "review")]
    for index, row in enumerate(rows, 1):
        rule = SubElement(dt, "rule", id=f"r{index}")
        for condition in row[:-1]:
            SubElement(SubElement(rule, "inputEntry"), "text").text = condition
        SubElement(SubElement(rule, "outputEntry"), "text").text = '"' + row[-1] + '"'
    return tostring(root, encoding="unicode")


def cure():
    gap, complete = [upstream_dmn.analyze_dmn_decision_table(table(flag), require_total_coverage=True)
                     for flag in (False, True)]
    require(not gap.is_valid and gap.diagnostics[0].code == "DMN_COVERAGE_GAP"
            and complete.is_valid, "DMN boundary")
    # Independent integer grid, assuming a breach and a cure have occurred.
    missing = [(notice, day) for excluded, intentional, notice, day in
               product((False, True), (False, True), (False, True), range(366))
               if not (excluded or intentional or (notice and day <= 30))]
    require(len(missing) == 701 and (False, 0) in missing and (True, 30) not in missing
            and (True, 31) in missing, "integer grid")
    return dict(code=gap.diagnostics[0].code, witness=list(gap.diagnostics[0].witness_items),
                integer_rows=8*366, unmatched_integer_rows=len(missing),
                notice_absent=sum(not n for n, _ in missing), after_day_30=sum(n for n, _ in missing),
                review_control=complete.is_valid)


def all_of(variables, formula):
    for name, sort in reversed(variables):
        formula = lg.ForAll(name, sort, formula)
    return formula


def scenarios():
    p, q, t, w = [lg.Var(name, sort) for name, sort in
                  (("p", "Party"), ("q", "Party"), ("t", "Tool"), ("w", "Work"))]
    a, d = lg.Const("anthropic_pbc", "Party"), lg.Const("indep_dev", "Party")
    cli, work = lg.Const("claude_code", "Tool"), lg.Const("mitnc_repo", "Work")
    pw = [("p", "Party"), ("w", "Work")]
    pqw = [("p", "Party"), ("q", "Party"), ("w", "Work")]
    ptqw = [("p", "Party"), ("t", "Tool"), ("q", "Party"), ("w", "Work")]
    atom = lg.Atom
    supply = atom("provides", (p, w, q))
    recipient = atom("excluded", (q,))
    breach = atom("breach2", (p, w))
    use = lg.And(atom("uses_tool", (p, w, t)), atom("hosted_by", (t, q)))
    goal = atom("licensed", (d, work))

    def ban(condition):
        left = lg.And(atom("licensee", (p,)), lg.And(recipient, condition))
        return all_of(pqw, lg.Implies(left, breach))

    posted = [
        atom("excluded", (a,)), ban(supply),
        all_of(pw, lg.Implies(breach, lg.Not(atom("licensed", (p, w))))),
        all_of(ptqw, lg.Implies(use, supply)), atom("licensee", (d,)),
        atom("hosted_by", (cli, a)), atom("uses_tool", (d, work, cli)),
    ]
    # Knowledge and actual transmission are separate facts in this alternative.
    guarded = list(posted)
    guarded[1] = ban(lg.And(supply, atom("knows", (p, w, q))))
    guarded[3] = all_of(ptqw, lg.Implies(lg.And(use, atom("sends", (p, w, t))), supply))
    tx = atom("sends", (d, work, cli))
    knows = atom("knows", (d, work, a))
    return {"posted": posted, "no_bridge": posted[:3] + posted[4:], "use_only": guarded,
            "sent_only": [*guarded, tx], "known_only": [*guarded, knows],
            "sent_and_known": [*guarded, tx, knows]}, goal


def query(premises, goal):
    return {"premises": [json_ast.formula_to_dict(f) for f in premises],
            "conclusion": json_ast.formula_to_dict(goal)}


def questions():
    variants, goal = scenarios()
    result = {k: query(v, goal) for k, v in variants.items()}
    # Project status does not assign each member a status. Compare adding that assumption.
    x = lg.Var("x", "Paper")
    status = lg.Atom("project_unchecked")
    member = lg.Atom("listed", (x,))
    label = lg.Atom("paper_unchecked", (x,))
    every = lg.ForAll("x", "Paper", lg.Implies(member, label))
    some = lg.Exists("x", "Paper", member)
    result["catalog"] = query([status, some], every)
    result["inheritance_assumed"] = query([status, some, lg.Implies(status, every)], every)
    # Test the missing link, not the truth of any paper or proof.
    for case, noun, observed, asserted in (
        ("revision", "Note", "translation_difficulty", "confirmed_source_error"),
        ("archive", "Entry", "statement_listed", "proof_verified"),
    ):
        item = lg.Var("item", noun)
        weak, strong = lg.Atom(observed, (item,)), lg.Atom(asserted, (item,))
        bridge = lg.ForAll("item", noun, lg.Implies(weak, strong))
        present = lg.Exists("item", noun, weak)
        conclusion = lg.Exists("item", noun, strong) if case == "revision" else bridge
        result[case] = query([present], conclusion)
        # Positive controls add the missing relationship explicitly.
        added = bridge if case == "revision" else lg.ForAll("item", noun, strong)
        result[case + "_assumed"] = query([present, added], conclusion)
    return result


def verify_packets(packets):
    expected = questions()
    require(set(packets) == set(expected), "packet inventory")
    return {k: receipts.verify(q, packets[k])["verdict"] for k, q in expected.items()}


def bridge(packets=None):
    if packets is None:
        packets = {k: receipts.loads(receipts.dumps(receipts.issue(q))) for k, q in questions().items()}
    verdicts = verify_packets(packets)
    for k, v in verdicts.items():
        expected = ("REFUTED" if k in ("posted", "sent_and_known") else
                    "ENTAILED" if k.endswith("_assumed") else "NOT_ENTAILED")
        require(v == expected, "unexpected " + k + " verdict " + v)
    variants, goal = scenarios()
    original = variants["posted"]
    status = l0_calculus.check_consistency(original).verdict.value
    require(status == "CONSISTENT", "original premises")
    # An explicit reconstruction, not a claim that the hidden two premises were these.
    event = lg.Atom("protected_independent_use")
    core = l0_calculus.extract_unsat_core_report([*original, event, lg.Implies(event, goal)])
    require(core and len(core.indices) == 9 and len(core.deletion_models) == 9,
            "reconstructed core")
    return dict(packets=packets, verdicts=verdicts, sha256=packets["posted"]["sha256"],
                posted_consistency=status, reconstructed_core=list(core.indices),
                minimality=core.minimality_status)
