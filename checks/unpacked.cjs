// Test only the transported ZIP in a new directory, without Python on PATH.
const fs = require('node:fs'), path = require('node:path'), os = require('node:os');
const {execFileSync, spawnSync} = require('node:child_process');
const assert = require('node:assert/strict');
const hash = file => require('node:crypto').createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const base = path.resolve(process.argv[2]);
const target = process.argv[3];
const win = process.platform === 'win32', mac = process.platform === 'darwin';
const receipt = JSON.parse(fs.readFileSync(path.join(base, 'receipt.json'), 'utf8'));
assert.equal(target, receipt.target);
assert.equal(receipt.archive, `Elephant-Local-${target}.zip`);
const zip = path.join(base, receipt.archive);
assert.equal(hash(zip), receipt.sha256);
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'elephant 验收 '));
try {
  if (win) {
    execFileSync('pwsh', ['-NoProfile', '-NonInteractive', '-Command',
      'Expand-Archive -LiteralPath $env:EL_ZIP -DestinationPath $env:EL_DIR -ErrorAction Stop'],
      {env:{...process.env, EL_ZIP:zip, EL_DIR:tmp}});
  } else {
    execFileSync('/usr/bin/unzip', ['-q', zip, '-d', tmp]);
  }
  const app = path.join(tmp, 'Elephant Local');
  const bin = path.join(app, win ? 'Elephant.exe' : 'Elephant');
  assert.equal(hash(bin), receipt.executable);
  const entry = mac ? path.join(app, 'Elephant.command') : bin;
  const work = path.join(tmp, '测试 space');
  fs.mkdirSync(work);
  const env = {HOME:work, USERPROFILE:work, PATH:work, TMPDIR:work, TEMP:work, TMP:work, LANG:'en_US.UTF-8'};
  if (win) {
    env.SystemRoot = process.env.SystemRoot;
    env.PROCESSOR_ARCHITECTURE = process.env.PROCESSOR_ARCHITECTURE;
  }
  function run(args, status=0, input='') {
    const res = spawnSync(entry, ['--data', path.join(work,'records'), ...args],
                         {env, cwd:work, timeout:60000, input, encoding:'utf8'});
    if (res.error) throw res.error;
    assert.equal(res.status, status, res.stderr);
    return args.length ? JSON.parse(res.stdout) : res.stdout;
  }
  const doc = run(['doctor']);
  assert.deepEqual(doc, receipt.runtime);
  assert.equal(doc.frozen, true);
  assert.equal(doc.platform, process.platform);
  assert.equal(target, (win ? 'windows' : mac ? 'macos' : 'linux') + '-' + doc.arch);
  assert.deepEqual(run(['list']), []);
  run(['add','A','source','原始记录']);
  run(['add','B','A','后续']);
  run(['add','C','other','保留']);
  assert.equal(run(['list'])[0].text, '原始记录');
  assert.equal(run(['revoke','source','修订']).affected, 2);
  assert.equal(run(['add','D','B','stale'],2).error,'revoked');
  assert.deepEqual(run(['list']).map(r=>r.revoked), [true,true,false]);
  assert.match(run([],0,'0\n'), /Elephant Local/);
  console.log(JSON.stringify({target, archive:receipt.sha256, runtime:doc, status:'passed'}));
} finally {fs.rmSync(tmp, {recursive:true, force:true});}
