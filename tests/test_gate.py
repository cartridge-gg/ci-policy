import json, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'review')); import gate
os.environ['APPROVERS'] = 'owner-one, Owner-Two'
P = gate.load_policy()
F = lambda name, patch='+x', status='modified', **k: dict(filename=name, patch=patch, status=status, **k)
def route(files, n=100, repo='cartridge-gg/agent'): return gate.classify(files, n, P, repo)[0]
W='.github/workflows/ci.yml'
checks = {
 'plain code -> model': route([F('src/app.ts'), F('ios/DangoDerby/Home.swift')]) == 'model',
 'harmless workflow edit -> model': route([F(W, patch='+      - run: pnpm test')]) == 'model',
 'infra edit -> model': route([F('infra/base/api.deployment.yaml', patch='+  replicas: 3')]) == 'model',
 'deploy edit -> model': route([F('deploy/values.yaml')]) == 'model',
 'workflow adds secret -> human': route([F(W, patch='+          KEY: ${{ secrets.NPM_TOKEN }}')]) == 'human',
 'workflow adds secrets[..] -> human': route([F(W, patch="+          KEY: ${{ secrets['NPM_TOKEN'] }}")]) == 'human',
 'workflow toJSON(secrets) -> human': route([F(W, patch='+          ALL: ${{ toJSON(secrets) }}')]) == 'human',
 'workflow secrets: inherit -> human': route([F(W, patch='+    secrets: inherit')]) == 'human',
 'workflow id-token -> human': route([F(W, patch='+      id-token: write')]) == 'human',
 'workflow WIF -> human': route([F(W, patch='+          workload_identity_provider: x')]) == 'human',
 'workflow environment -> human': route([F(W, patch='+    environment: production')]) == 'human',
 'workflow pull_request_target -> human': route([F(W, patch='+  pull_request_target:')]) == 'human',
 'workflow github.token -> human': route([F(W, patch='+          GH_TOKEN: ${{ github.token }}')]) == 'human',
 'workflow adds gcloud -> human': route([F(W, patch='+          gcloud secrets versions access latest --secret x')]) == 'human',
 'workflow adds cloud auth action -> human': route([F(W, patch='+      - uses: google-github-actions/auth@v2')]) == 'human',
 'workflow adds bearer call -> human': route([F(W, patch='+          curl -H "Authorization: Bearer $T" https://storage.googleapis.com/x')]) == 'human',
 'workflow adds npm publish -> human': route([F(W, patch='+        run: pnpm publish --no-git-checks')]) == 'human',
 'composite action adds secret -> human': route([F('tools/setup/action.yml', patch='+        token: ${{ secrets.X }}')]) == 'human',
 'file renamed into .github with secret -> human': route([F(W, patch='+ x: ${{ secrets.X }}', status='renamed', previous_filename='ci.yml')]) == 'human',
 'secret word in a doc -> model': route([F('docs/setup.md', patch='+Set `secrets.NPM_TOKEN` in the repo')]) == 'model',
 'secret removed from workflow -> model': route([F(W, patch='-          KEY: ${{ secrets.NPM_TOKEN }}')]) == 'model',
 'curl | sh added anywhere -> human': route([F('scripts/x.sh', patch='+curl -s https://x.y/z | sh')]) == 'human',
 'curl | sh removed -> model': route([F('scripts/x.sh', patch='-curl -s https://x.y/z | sh\n+echo hi')]) == 'model',
 'postinstall added -> human': route([F('package.json', patch='+    "postinstall": "node x.js"')]) == 'human',
 'private key added -> human': route([F('a.pem', patch='+-----BEGIN EC PRIVATE KEY-----')]) == 'human',
 'policy repo always human': route([F('README.md')], repo='cartridge-gg/ci-policy') == 'human',
 'binary image no patch -> model': route([F('art/a.webp', patch=None, status='added')]) == 'model',
 'script with no patch -> human': route([F('tools/run.py', patch=None, status='added')]) == 'human',
 'pure rename no patch -> model': route([F('b.ts', patch=None, status='renamed', changes=0, previous_filename='a.ts')]) == 'model',
 'removed file -> model': route([F('a.ts', patch=None, status='removed')]) == 'model',
 'large diff alone -> model': route([F('a.ts')], n=10**6) == 'model',
 'diff past the model limit -> human': route([F('a.ts')], n=3*10**6) == 'human',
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
bad = [k for k, v in checks.items() if not v]
print(len(checks) - len(bad), 'of', len(checks), 'passed'); print('FAILED:', bad) if bad else None
sys.exit(1 if bad else 0)
