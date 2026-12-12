import os,json,sys,subprocess as sp,tempfile
from pathlib import Path
G=lambda *args:sp.check_output(['git','-c','user.name=CI','-c','user.email=ci@example.invalid',*args],text=True).strip()

def merge(left,right,squash):
    t=G('merge-tree','--write-tree',left,right)
    return G('commit-tree',t,'-p',left,*([] if squash else ['-p',right]),'-m','Disposable Git merge')


def replay(heads, union, folder):
    cases={'watch':{'card-measurement','batch-retry'},'guard':{'fuzzy-overlap','host-contract'}}
    # The rule engine is itself a behavior change, not an empty table relocation.
    control = merge(heads['foundation'], heads['replay'], False)
    out = folder/'engine'
    command = [sys.executable, '-I', str(union/'kernel/merge_receipt.py'), '--repo', '.', '--out', str(out)]
    sp.run(command+['--base',heads['foundation'],'--candidate',heads['replay'],'--merge',control],check=True)
    sp.run(command+['--verify'],check=True)
    receipt = json.loads((out/'receipt.json').read_bytes())
    assert receipt['classification']=='regression' and set(receipt['cases'])=={'replay-selection'}
    print('ENGINE_OK', receipt['merge_tree'])
    for first,second in [('watch','guard'),('guard','watch')]:
        for squash in [False,True]:
            tip=merge(heads['replay'],heads[first],squash)
            tip=merge(tip,heads['native'],not squash)
            merged=merge(tip,heads[second],False)
            step=folder/(first+'-'+str(squash))
            cmd=[sys.executable,'-I',str(union/'kernel/merge_receipt.py'),'--repo','.', '--out',str(step)]
            sp.run(cmd+['--base',tip,'--candidate',heads[second],'--merge',merged],check=True)
            sp.run(cmd+['--verify'],check=True)
            doc=json.loads((step/'receipt.json').read_bytes())
            assert set(doc['cases'])==cases[second] and doc['merge_tree']==G('rev-parse',merged+'^{tree}')
            for case in sorted(cases[second]):
                codes={k:v['exit'] for k,v in doc['cases'][case]['stages'].items()}
                assert codes==dict(base=1,merged=0,allowed=0,withdrawn=1)
                print('OFFLINE_OK',first,'squash',squash,case,codes)

if __name__=='__main__':
    heads=json.loads(Path(sys.argv[1]).read_bytes()); union=Path(sys.argv[2]).resolve()
    replay(heads,union,Path(sys.argv[3]).resolve())
