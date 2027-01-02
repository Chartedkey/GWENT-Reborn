"""Use the staged Mac launch context with disposable paths and the actual pinned module."""
import ast,contextlib,hashlib,os,shutil,sys,tempfile
from pathlib import Path
src=Path(sys.argv[1])/'mac/prototype.py'
tree=ast.parse(src.read_bytes())
tree.body=[x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name in ('digest','verify','gold_caption')]
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    ns=dict(globals(),__file__=str(root/'prototype.py'))
    exec(compile(tree,str(src),'exec'),ns)
    caption=ns['gold_caption']
    class Storage:
        def path(self,name):return root/name
    storage=Storage()
    name='RebornKegGold.dll'
    source=root/'session-assets'/name
    source.parent.mkdir()
    target=root/'Game/Client/Mods'/name
    target.parent.mkdir(parents=True)
    (root/'Profiles/W4').mkdir(parents=True)
    shutil.copyfile(src.parents[1]/'tools'/name,source)
    with caption(storage,False) as tag:assert not tag and not target.exists()
    with caption(storage,True) as tag:assert tag=='server' and target.read_bytes()==source.read_bytes()
    assert not target.exists()
    target.write_bytes(b'foreign')
    with caption(storage,True) as tag:assert not tag
    assert target.read_bytes()==b'foreign'
    target.unlink()
    target.symlink_to(source)
    with caption(storage,True) as tag:assert not tag
    assert target.is_symlink()
    target.unlink()
    source.write_bytes(b'incorrect')
    with caption(storage,True) as tag:assert not tag and not target.exists()
    print('PASS mac session, cleanup, disabled, foreign, symlink, incorrect source')
