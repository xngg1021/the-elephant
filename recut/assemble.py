"""Rehearse ordinary merges and delta-only transplants after a squash."""
from pathlib import Path
import json
import os
import subprocess as sp
import sys
import tempfile
from replay import G as git, merge


def transplant(tip, head, parent):
    patch = sp.check_output(['git','diff','--binary',parent,head])
    with tempfile.TemporaryDirectory() as d:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(d)/'index'))
        sp.run(['git','read-tree',tip],env=env,check=True)
        sp.run(['git','apply','--cached','--whitespace=error','-'],input=patch,env=env,check=True)
        tree = sp.check_output(['git','write-tree'],env=env).decode().strip()
        return git('commit-tree',tree,'-p',tip,'-m','Rehearsal only')


def assemble(heads, base, expected):
    touched = set()
    parents = {}
    for name, head in heads.items():
        parent = base if name=='foundation' else heads['ark' if name in ('publish','edition') else 'foundation']
        assert git('merge-base',head,parent)==parent and head != parent, name
        parents[name] = parent
        git('diff','--check',parent,head)
        assert git('rev-parse',head+':LICENSE')==git('rev-parse',base+':LICENSE')
        paths = set(git('diff','--no-renames','--name-only',parent,head).splitlines())
        if name!='foundation':
            assert not touched.intersection(paths), name
            touched.update(paths)
        print('CUT',name,head,git('rev-parse',head+'^{tree}'))
    tip = base
    for head in heads.values():
        tip = merge(tip,head,False)
    assert git('rev-parse',tip+'^{tree}')==expected
    reverse = ['foundation','ark','replay','edition','publish','guard','native','watch']
    assert set(reverse)==set(heads)
    for order in (list(heads),reverse):
        rebased = base
        for key in order:
            rebased = transplant(rebased,heads[key],parents[key])
        assert git('rev-parse',rebased+'^{tree}')==expected
        print('TRANSPLANT',expected,*order)
    return tip


if __name__=='__main__':
    heads = json.loads(Path('recut/heads.json').read_bytes())
    tip = assemble(heads,os.environ['BASE'],os.environ['EXPECTED_TREE'])
    git('-c','core.autocrlf=false','worktree','add','-q','--detach','combined',tip)
    for name,head in heads.items():
        git('-c','core.autocrlf=false','worktree','add','-q','--detach','case-'+name,head)
    print('MERGED',tip,os.environ['EXPECTED_TREE'])
