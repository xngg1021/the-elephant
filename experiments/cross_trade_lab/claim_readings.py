"""Case 001, independent reconstructions of tracks 1, 4 and 5.

These are bounded readings supplied by the analyst. Logos checks the encoding.
Neither the predicate choices nor a countermodel determine enforceability.
"""
import hashlib
import re

from logos_engine import compare, json_ast, l0_calculus as logic, reglint
from logos_engine import And, Atom, Implies, Not, Or


def require(ok, label):
    if not ok:
        raise ValueError(label)


def terms(source):
    # Collect quoted labels and explicit "means" definitions in this edition.
    definitions = {m[1]: source.count("\n", 0, m.start()) + 1
                   for m in re.finditer(r'"([^"\n]+)"(?=\)| means|, where)', source)}
    chunks = re.split(r"(?m)^[1-3]\. ", source)
    sections = ["Preamble", "Section 1", "Section 2", "Section 3"]
    clauses = [reglint.ClauseEntry(section, " ".join(text.split()),
                                   defined_terms=tuple(k for k in definitions if f'"{k}"' in text))
               for section, text in zip(sections, chunks, strict=True)]
    selected = ("derivative work", "machine-readable", "operating for the benefit of",
                "unintentional breach", "patent")
    # Reglint also flags a required term that never occurs. Require actual hits.
    required = (*definitions, *selected)
    report = reglint.lint_clause_document(clauses, required_terms=required)
    code = "REGLINT_UNDEFINED_RESTRICTED_TERM"
    findings = {d.witness_items[0]: list(d.witness_items[1:])
                for d in report.diagnostics if d.code == code}
    require(set(findings) == set(selected) and all(findings.values()), "term evidence")
    supplied = reglint.ClauseEntry("Synthetic glossary", "", defined_terms=selected)
    control = reglint.lint_clause_document([*clauses, supplied], required_terms=required)
    require(control.is_clean, "supplied definitions")
    return dict(definitions=definitions, capitalized=[k for k in definitions if k[0].isupper()],
                code=code, findings=findings, control_defined=[d.code for d in control.diagnostics])


def replay(model, premises, contrary):
    """Check a serialized witness against the complete serialized vocabulary."""
    query = dict(premises=[json_ast.formula_to_dict(x) for x in premises],
                 conclusion=json_ast.formula_to_dict(contrary))
    packed = json_ast.countermodel_to_dict(model)
    cm = json_ast.countermodel_from_dict(packed)
    formulas = [json_ast.formula_from_dict(f) for f in [*query["premises"], query["conclusion"]]]
    require(logic.verify_countermodel_well_formed(cm, formulas=formulas)[0], "ill-formed witness")
    values = [logic.eval_in_model(cm, cm.root_world, f, strict_vocabulary=True) for f in formulas]
    require(all(values[:-1]) and not values[-1], "witness replay")
    return dict(query=query, countermodel=packed)


def scope():
    # One excluded-party access suffices to test an unconditional headline.
    # The three possible grounds are hypothetical conditions, not legal findings.
    access, reserve, ban = map(Atom, ("excluded_read_or_eval", "rights_reserved", "binding_ban"))
    grounds = Or(And(Atom("copyright_act"), Not(Atom("exception"))),
                 Or(Atom("contract_assent"), Atom("effective_machine_reservation")))
    narrow = Implies(access, reserve)
    source = And(narrow, Implies(ban, grounds))
    headline = Implies(access, ban)
    purify = logic.evaluate_purification_conservativity
    status, model, _ = purify([source], [headline])
    verdict = logic.check_entailment([source], headline).verdict.value
    control = purify([source], [narrow])[0]
    require((status, verdict, control) == ("OVERCOMMITTED", "NOT_ENTAILED", "ENTAILED")
            and model is not None, "scope discriminator")
    return dict(status=status, headline=verdict, control=control, **replay(model, [source], headline))


def readings():
    # Each expression denotes a restriction triggered for a single event.
    # "eligible" encodes a proposed exception, not language in the license.
    names = ("direct_excluded_use", "knowingly_provided", "user_directed", "transient",
             "retention", "training", "eligible")
    direct, sent, user, transient, retention, training, eligible = map(Atom, names)
    exception = And(And(user, transient), And(Not(retention), Not(training)))
    background = [Implies(eligible, exception), Implies(exception, eligible)]
    literal = Or(direct, sent)
    alternative = Or(direct, And(sent, Not(eligible)))
    signature = compare.ExternalSignatureSpec(signature_id="mitnc-sec2c-readings-v1",
                                              predicates={name: () for name in names})
    report = compare.compare_formalizations([literal], [alternative], shared_background=background,
                                             require_shared_vocabulary=True, external_signature=signature)
    require(report.verdict == "DIVERGENT_WITH_COUNTERMODEL" and report.b_entails_a == "ENTAILED",
            "missing one-way split")
    split, = report.difference_scenarios
    require(split.direction == "A_TRUE_B_FALSE", "unexpected divergence")
    model = split.countermodel
    witness = {k: logic.eval_in_model(model, model.root_world, Atom(k), strict_vocabulary=True)
               for k in names}
    controls = {}
    for name, facts in {
        "direct": [direct], "local": [Not(direct), Not(sent)],
        "retention": [sent, retention], "training": [sent, training],
        "ephemeral": [Not(direct), sent, user, transient, Not(retention), Not(training)]
    }.items():
        controls[name] = [logic.check_entailment(background + facts, policy).verdict.value
                          for policy in (literal, alternative)]
    require(controls["direct"] == controls["training"] == controls["retention"] == ["ENTAILED"] * 2
            and controls["ephemeral"] == ["ENTAILED", "REFUTED"]
            and controls["local"] == ["REFUTED"] * 2, "reading controls")
    return dict(verdict=report.verdict, signature=signature.signature_id, controls=controls,
                witness=witness, **replay(model, [*background, literal], alternative))


def run(source: str) -> dict:
    require(hashlib.sha256(source.encode()).hexdigest() ==
            "2090f6c6012b88de074e5c60de0a0fcd54bccae4b6250be747ebe0e90c9dfb71", "edition drift")
    return dict(terms=terms(source), scope=scope(), readings=readings())
