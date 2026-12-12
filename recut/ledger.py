import hashlib,json,os,subprocess as sp,sys,tempfile
from pathlib import Path

def git(*args):
    return sp.check_output(['git','-c','user.name=CI','-c','user.email=ci@example.invalid',*args]).decode().strip()


def main():
    src, ledger, engine = sys.argv[1:]
    engine = Path(engine).resolve()
    edition = 'archive/ark-3.1.0-edition-1'
    old = '776805fe6b9ae2c5748b18d5afa9ad7c814ef38d'
    paths = git('ls-tree','-r','--name-only',old,'--',edition).splitlines()
    assert len(paths)==47
    command = [sys.executable,'kernel/exports.py']
    tree = git('merge-tree','--write-tree',src,ledger)
    assert tree == git('rev-parse',ledger+'^{tree}')
    with tempfile.TemporaryDirectory() as workspace:
        sp.run([sys.executable, '-m', 'checks.delivery', ledger, workspace], cwd=engine, check=True)
        for name in ('ledger', 'ledger-tip'):
            git('worktree', 'remove', str(Path(workspace)/name))
    for mode in ('merge','squash'):
        args = ['-p',ledger] if mode=='merge' else []
        commit = git('commit-tree',tree,'-p',src,*args,'-m','Ledger rehearsal')
        assert sp.run(['git','merge-base','--is-ancestor',ledger,commit]).returncode==int(mode=='squash')
        selected = sp.check_output(command+[os.getcwd(),'--locate',commit],cwd=engine,text=True).strip()
        assert selected==commit
        work = Path('historical-'+mode).resolve()
        git('-c','core.autocrlf='+('true' if mode=='squash' else 'false'),'worktree','add','-q','--detach',str(work),selected)
        pins=json.loads((work/'kernel/receipts.json').read_bytes())['files']
        assert len(pins)==74 and all(hashlib.sha256((work/n).read_bytes()).hexdigest()==h for n,h in pins.items())
        run=command+[str(work)]
        sp.run(run,cwd=engine,check=True)
        sp.run([sys.executable,'-m','bot.bundles',str(work/'bot/receipts')],cwd=engine,check=True)
        assert not (work/edition).exists()
        dst=Path('site-'+mode).resolve()
        sp.run([sys.executable,'render_site.py','--ledger',str(work),'--out',str(dst)],cwd=engine,check=True)
        assert all((dst/name).stat().st_size>0 for name in ['index.html',edition+'.sha256.txt.html'])
        sp.run(run+['--build-edition'],cwd=engine,check=True)
        assert set(paths)=={p.relative_to(work).as_posix() for p in (work/edition).rglob('*') if p.is_file()}
        assert all((work/p).read_bytes()==sp.check_output(['git','show',old+':'+p]) for p in paths)
        result=sp.run(run+['--build-edition'],cwd=engine,capture_output=True)
        assert result.returncode!=0 and b'refusing to replace' in result.stderr
        if mode=='merge':
            old_check=sp.run(run+['--audit-originals','b34eed2717e17fbf51e87968af1ac65c4b917c0e'],cwd=engine,capture_output=True)
            assert old_check.returncode==1 and b'23 original pairs, 10 failed' in old_check.stdout
        print('EDITION_OK',mode,len(pins),len(paths),'duplicate rejected')

if __name__=='__main__':
    main()
