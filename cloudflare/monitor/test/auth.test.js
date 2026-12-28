import test from "node:test";
import assert from "node:assert/strict";
import { webcrypto } from "node:crypto";
import { verifyGitHubActionsOidcToken } from "../auth.js";

const NOW = 1_798_476_000_000;
const REPOSITORY = "hillstreet-org/open-trade";
const WORKFLOW_FILE = ".github/workflows/market-monitor.yml";

function b64url(value) {
  return Buffer.from(value).toString("base64url");
}

async function signedToken(privateKey, payload) {
  const header = b64url(JSON.stringify({ alg: "RS256", kid: "test-key", typ: "JWT" }));
  const body = b64url(JSON.stringify(payload));
  const signingInput = `${header}.${body}`;
  const signature = await webcrypto.subtle.sign(
    "RSASSA-PKCS1-v1_5",
    privateKey,
    new TextEncoder().encode(signingInput),
  );
  return `${signingInput}.${Buffer.from(signature).toString("base64url")}`;
}

async function fixture(overrides = {}) {
  const pair = await webcrypto.subtle.generateKey(
    { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" },
    true,
    ["sign", "verify"],
  );
  const jwk = await webcrypto.subtle.exportKey("jwk", pair.publicKey);
  jwk.kid = "test-key";
  jwk.alg = "RS256";
  jwk.use = "sig";
  const payload = {
    iss: "https://token.actions.githubusercontent.com",
    aud: "open-trade-monitor",
    exp: Math.floor(NOW / 1000) + 3600,
    nbf: Math.floor(NOW / 1000) - 10,
    repository: REPOSITORY,
    repository_id: "1460415616",
    repository_owner: "hillstreet-org",
    repository_owner_id: "362638706",
    workflow_ref: `${REPOSITORY}/${WORKFLOW_FILE}@refs/heads/main`,
    event_name: "schedule",
    sub: `repo:${REPOSITORY}:ref:refs/heads/main`,
    ...overrides,
  };
  const token = await signedToken(pair.privateKey, payload);
  const fetcher = async () => new Response(JSON.stringify({ keys: [jwk] }), { status: 200 });
  return { token, fetcher, pair, payload };
}

test("accepts a correctly signed GitHub Actions OIDC token for the monitor workflow", async () => {
  const f = await fixture();
  const claims = await verifyGitHubActionsOidcToken(f.token, {
    audience: "open-trade-monitor",
    repository: REPOSITORY,
    repositoryId: "1460415616",
    owner: "hillstreet-org",
    ownerId: "362638706",
    workflowFile: WORKFLOW_FILE,
    now: NOW,
    fetcher: f.fetcher,
    cryptoProvider: webcrypto,
  });
  assert.equal(claims.event_name, "schedule");
});

test("rejects a token issued for another repository", async () => {
  const f = await fixture({ repository: "other-org/other-repo" });
  await assert.rejects(
    verifyGitHubActionsOidcToken(f.token, {
      audience: "open-trade-monitor", repository: REPOSITORY, repositoryId: "1460415616",
      owner: "hillstreet-org", ownerId: "362638706", workflowFile: WORKFLOW_FILE,
      now: NOW, fetcher: f.fetcher, cryptoProvider: webcrypto,
    }),
    /REPOSITORY_/,
  );
});

test("rejects an expired token", async () => {
  const f = await fixture({ exp: Math.floor(NOW / 1000) - 1 });
  await assert.rejects(
    verifyGitHubActionsOidcToken(f.token, {
      audience: "open-trade-monitor", repository: REPOSITORY, repositoryId: "1460415616",
      owner: "hillstreet-org", ownerId: "362638706", workflowFile: WORKFLOW_FILE,
      now: NOW, fetcher: f.fetcher, cryptoProvider: webcrypto,
    }),
    /EXPIRED/,
  );
});

test("rejects a token signed by a key not in GitHub's JWKS", async () => {
  const f = await fixture();
  const other = await webcrypto.subtle.generateKey(
    { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" },
    true,
    ["sign", "verify"],
  );
  const forged = await signedToken(other.privateKey, f.payload);
  await assert.rejects(
    verifyGitHubActionsOidcToken(forged, {
      audience: "open-trade-monitor", repository: REPOSITORY, repositoryId: "1460415616",
      owner: "hillstreet-org", ownerId: "362638706", workflowFile: WORKFLOW_FILE,
      now: NOW, fetcher: f.fetcher, cryptoProvider: webcrypto,
    }),
    /SIGNATURE_/,
  );
});


test("accepts push-triggered validation only from the dedicated feature branch", async () => {
  const f = await fixture({
    event_name: "push",
    ref: "refs/heads/feat/cloudflare-top10-monitor-20261228",
    workflow_ref: `${REPOSITORY}/${WORKFLOW_FILE}@refs/heads/feat/cloudflare-top10-monitor-20261228`,
    sub: `repo:${REPOSITORY}:ref:refs/heads/feat/cloudflare-top10-monitor-20261228`,
  });
  const claims = await verifyGitHubActionsOidcToken(f.token, {
    audience: "open-trade-monitor", repository: REPOSITORY, repositoryId: "1460415616",
    owner: "hillstreet-org", ownerId: "362638706", workflowFile: WORKFLOW_FILE,
    now: NOW, fetcher: f.fetcher, cryptoProvider: webcrypto,
  });
  assert.equal(claims.event_name, "push");
});

test("rejects push-triggered validation from other branches", async () => {
  const f = await fixture({
    event_name: "push",
    ref: "refs/heads/main",
  });
  await assert.rejects(
    verifyGitHubActionsOidcToken(f.token, {
      audience: "open-trade-monitor", repository: REPOSITORY, repositoryId: "1460415616",
      owner: "hillstreet-org", ownerId: "362638706", workflowFile: WORKFLOW_FILE,
      now: NOW, fetcher: f.fetcher, cryptoProvider: webcrypto,
    }),
    /EVENT_INVALID/,
  );
});