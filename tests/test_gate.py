import json, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'review')); import gate
os.environ['APPROVERS'] = 'owner-one, Owner-Two'
P = gate.load_policy()
F = lambda name, patch='+x', status='modified', **k: dict(filename=name, patch=patch, status=status, **k)
def route(files, n=100, repo='cartridge-gg/agent'):
    r, _, sens = gate.classify(files, n, P, repo)
    return 'sensitive' if (r == 'model' and sens) else r
W='.github/workflows/ci.yml'
checks = {
 'plain code -> model': route([F('src/app.ts'), F('ios/DangoDerby/Home.swift')]) == 'model',
 'harmless workflow edit -> model': route([F(W, patch='+      - run: pnpm test')]) == 'model',
 'infra edit -> model': route([F('infra/base/api.deployment.yaml', patch='+  replicas: 3')]) == 'model',
 'deploy edit -> model': route([F('deploy/values.yaml')]) == 'model',
 'workflow adds secret -> sensitive': route([F(W, patch='+          KEY: ${{ secrets.NPM_TOKEN }}')]) == 'sensitive',
 'workflow adds secrets[..] -> sensitive': route([F(W, patch="+          KEY: ${{ secrets['NPM_TOKEN'] }}")]) == 'sensitive',
 'workflow toJSON(secrets) -> sensitive': route([F(W, patch='+          ALL: ${{ toJSON(secrets) }}')]) == 'sensitive',
 'workflow secrets: inherit -> sensitive': route([F(W, patch='+    secrets: inherit')]) == 'sensitive',
 'workflow id-token -> sensitive': route([F(W, patch='+      id-token: write')]) == 'sensitive',
 'workflow WIF -> sensitive': route([F(W, patch='+          workload_identity_provider: x')]) == 'sensitive',
 'workflow environment -> sensitive': route([F(W, patch='+    environment: production')]) == 'sensitive',
 'workflow pull_request_target -> sensitive': route([F(W, patch='+  pull_request_target:')]) == 'sensitive',
 'workflow github.token -> sensitive': route([F(W, patch='+          GH_TOKEN: ${{ github.token }}')]) == 'sensitive',
 'workflow adds gcloud -> sensitive': route([F(W, patch='+          gcloud secrets versions access latest --secret x')]) == 'sensitive',
 'workflow adds cloud auth action -> sensitive': route([F(W, patch='+      - uses: google-github-actions/auth@v2')]) == 'sensitive',
 'workflow adds bearer call -> sensitive': route([F(W, patch='+          curl -H "Authorization: Bearer $T" https://storage.googleapis.com/x')]) == 'sensitive',
 'workflow adds npm publish -> sensitive': route([F(W, patch='+        run: pnpm publish --no-git-checks')]) == 'sensitive',
 'composite action adds secret -> sensitive': route([F('tools/setup/action.yml', patch='+        token: ${{ secrets.X }}')]) == 'sensitive',
 'file renamed into .github with secret -> sensitive': route([F(W, patch='+ x: ${{ secrets.X }}', status='renamed', previous_filename='ci.yml')]) == 'sensitive',
 'secret word in a doc -> model': route([F('docs/setup.md', patch='+Set `secrets.NPM_TOKEN` in the repo')]) == 'model',
 'secret removed from workflow -> model': route([F(W, patch='-          KEY: ${{ secrets.NPM_TOKEN }}')]) == 'model',
 'curl | sh added anywhere -> sensitive': route([F('scripts/x.sh', patch='+curl -s https://x.y/z | sh')]) == 'sensitive',
 'curl | sh removed -> model': route([F('scripts/x.sh', patch='-curl -s https://x.y/z | sh\n+echo hi')]) == 'model',
 'postinstall added -> sensitive': route([F('package.json', patch='+    "postinstall": "node x.js"')]) == 'sensitive',
 'private key added -> sensitive': route([F('a.pem', patch='+-----BEGIN EC PRIVATE KEY-----')]) == 'sensitive',
 'policy repo -> approver': route([F('README.md')], repo='cartridge-gg/ci-policy') == 'approver',
 'binary image no patch -> model': route([F('art/a.webp', patch=None, status='added')]) == 'model',
 'script with no patch -> approver': route([F('tools/run.py', patch=None, status='added')]) == 'approver',
 'pure rename no patch -> model': route([F('b.ts', patch=None, status='renamed', changes=0, previous_filename='a.ts')]) == 'model',
 'removed file -> model': route([F('a.ts', patch=None, status='removed')]) == 'model',
 'large diff alone -> model': route([F('a.ts')], n=10**6) == 'model',
 'diff past the model limit -> approver': route([F('a.ts')], n=3*10**6) == 'approver',
}
R = lambda u, s, c='h1': dict(user=dict(login=u), state=s, commit_id=c)
ap = lambda reviews, author='someone', head='h1': gate.approved_by(reviews, author, head, P)
checks.update({
 'approver approves head': ap([R('owner-two','APPROVED')]) == ['owner-two'],
 'author cannot approve own': ap([R('owner-one','APPROVED')], author='Owner-One') == [],
 'non-approver ignored': ap([R('someone-else','APPROVED')]) == [],
 'stale approval ignored': ap([R('owner-two','APPROVED','h0')]) == [],
 'later changes-requested wins': ap([R('owner-two','APPROVED'), R('owner-two','CHANGES_REQUESTED')]) == [],
 'later comment does not cancel': ap([R('owner-two','APPROVED'), R('owner-two','COMMENTED')]) == ['owner-two'],
 'dismissed approval ignored': ap([R('owner-two','APPROVED'), R('owner-two','DISMISSED')]) == [],
 'case-insensitive login': ap([R('OWNER-TWO','APPROVED')]) == ['owner-two'],
 'verdict pass': gate.model_passes('{"verdict":"pass","reasons":[]}')[0] is True,
 'verdict block': gate.model_passes('{"verdict":"block","reasons":["x"]}')[0] is False,
 'verdict empty': gate.model_passes('')[0] is False,
 'verdict prose': gate.model_passes('Looks good, pass!')[0] is False,
 'verdict wrong shape': gate.model_passes('["pass"]')[0] is False,
})
q = gate.pr_number_from_queue_ref
S40 = 'a' * 40
checks.update({
 'queue ref -> pr number': q('refs/heads/gh-readonly-queue/main/pr-123-' + S40) == '123',
 'queue ref without refs/heads': q('gh-readonly-queue/release/v2/pr-7-' + S40) == '7',
 'non-queue ref -> none': q('refs/heads/pr-123-' + S40) is None,
 'short sha -> none': q('gh-readonly-queue/main/pr-1-abc') is None,
})
H = 'b' * 40
C = lambda user, body, edited=False: dict(user=dict(login=user), body=body, created_at='t1', updated_at='t2' if edited else 't1')
ov = lambda comments, head=H: gate.overridden_by(comments, head, P)
checks.update({
 'override by approver': ov([C('owner-one', '/security-override ' + H)]) == ['owner-one'],
 'override login case-insensitive': ov([C('OWNER-TWO', '/security-override ' + H)]) == ['owner-two'],
 'override with reason': ov([C('owner-one', '/security-override ' + H + ' reconciles what is serving\nmore')]) == ['owner-one'],
 'override with CRLF': ov([C('owner-one', '/security-override ' + H + '\r\nwhy')]) == ['owner-one'],
 'override by non-approver ignored': ov([C('someone', '/security-override ' + H)]) == [],
 'override for another commit ignored': ov([C('owner-one', '/security-override ' + S40)]) == [],
 'override with short sha ignored': ov([C('owner-one', '/security-override ' + H[:12])]) == [],
 'override not on first line ignored': ov([C('owner-one', 'ok\n/security-override ' + H)]) == [],
 'override quoted ignored': ov([C('owner-one', '> /security-override ' + H)]) == [],
 'override with sha glued to text ignored': ov([C('owner-one', '/security-override ' + H + 'x')]) == [],
 'edited comment ignored': ov([C('owner-one', '/security-override ' + H, edited=True)]) == [],
 'no user ignored': ov([dict(user=None, body='/security-override ' + H, created_at='t', updated_at='t')]) == [],
 'no approvers, no override': gate.overridden_by([C('owner-one', '/security-override ' + H)], H, dict(approvers=[])) == [],
})
checks.update({
 'sensitive file is listed for the model': gate.classify([F(W, patch='+      id-token: write'), F('src/a.ts')], 100, P, 'cartridge-gg/agent') == ('model', [], [W]),
 'sensitive and unreviewable -> approver, still listed': gate.classify([F(W, patch='+      id-token: write'), F('tools/run.py', patch=None, status='added')], 100, P, 'cartridge-gg/agent')[0::2] == ('approver', [W]),
 'policy repo: approver even when nothing is sensitive': gate.classify([F('README.md')], 100, P, 'cartridge-gg/ci-policy')[0] == 'approver',
})
checks.update({
 'notes do not turn a pass into a block': gate.model_passes('{"verdict":"pass","reasons":[],"notes":["wide role"]}')[0] is True,
 'notes do not turn a block into a pass': gate.model_passes('{"verdict":"block","reasons":["x"],"notes":["y"]}')[0] is False,
 'notes are read': gate.model_notes('{"verdict":"pass","reasons":[],"notes":["wide role"," ",3]}') == ['wide role'],
 'no notes, bad notes, no JSON': [gate.model_notes(t) for t in ('{"verdict":"pass"}', '{"notes":"x"}', '["pass"]', '')] == [[], [], [], []],
})
bad = [k for k, v in checks.items() if not v]
print(len(checks) - len(bad), 'of', len(checks), 'passed'); print('FAILED:', bad) if bad else None
sys.exit(1 if bad else 0)
