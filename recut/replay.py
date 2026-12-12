import os,json,sys,subprocess as sp,tempfile
from pathlib import Path
G=lambda *args:sp.check_output(['git','-c','user.name=CI','-c','user.email=ci@example.invalid',*args],text=True).strip()

def merge(left,right,squash):
    t=G('merge-tree','--write-tree',left,right)
    return G('commit-tree',t,'-p',left,*([] if squash else ['-p',right]),'-m','Disposable Git merge')


def replay(heads, union, folder):
    cases={'watch':'card-measurement','guard':'fuzzy-overlap'}
    for first,second in [('watch','guard'),('guard','watch')]:
        for squash in [False,True]:
            tip=merge(heads['replay'],heads[first],squash)
            tip=merge(tip,heads['native'],not squash)
            merged=merge(tip,heads[second],False)
            step=folder/(first+'-'+str(squash))
            cmd=[sys.executable,'-I',str(union/'kernel/merge_receipt.py'),'--repo','.', '--out',str(step)]
            sp.run(cmd+['--base',tip,'--candidate',heads[second],'--merge',merged],check=True)
            sp.run(cmd+['--verify'],check=True)
            doc=json.loads((step/'receipt.json').read_bytes());case=cases[second]
            assert set(doc['cases'])=={case} and doc['merge_tree']==G('rev-parse',merged+'^{tree}')
            codes={k:v['exit'] for k,v in doc['cases'][case]['stages'].items()}
            assert codes==dict(base=1,merged=0,allowed=0,withdrawn=1)
            print('OFFLINE_OK',first,'squash',squash,case,codes)

if __name__=='__main__':
    heads=json.loads(Path(sys.argv[1]).read_bytes()); union=Path(sys.argv[2]).resolve()
    replay(heads,union,Path(sys.argv[3]).resolve())
