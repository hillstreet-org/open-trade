const GITHUB_OIDC_ISSUER = "https://token.actions.githubusercontent.com";
const GITHUB_OIDC_JWKS = "https://token.actions.githubusercontent.com/.well-known/jwks";

function decodeBase64Url(value) {
  const base64 = value.replace(/-/g, "+").replace(/_/g, "/");
  const padded = base64.padEnd(Math.ceil(base64.length / 4) * 4, "=");
  const binary = atob(padded);
  return Uint8Array.from(binary, (character) => character.charCodeAt(0));
}

function decodeJsonSegment(value) {
  return JSON.parse(new TextDecoder().decode(decodeBase64Url(value)));
}

export async function verifyGitHubActionsOidcToken(token, options) {
  const {
    audience,
    repository,
    repositoryId,
    owner,
    ownerId,
    workflowFile,
    now = Date.now(),
    fetcher = fetch,
    cryptoProvider = globalThis.crypto,
  } = options || {};

  if (typeof token !== "string") throw new Error("OIDC_TOKEN_MISSING");
  const parts = token.split(".");
  if (parts.length !== 3) throw new Error("OIDC_TOKEN_FORMAT_INVALID");

  const header = decodeJsonSegment(parts[0]);
  const claims = decodeJsonSegment(parts[1]);
  if (header.alg !== "RS256" || typeof header.kid !== "string") {
    throw new Error("OIDC_ALGORITHM_INVALID");
  }

  const jwksResponse = await fetcher(GITHUB_OIDC_JWKS, {
    headers: { accept: "application/json" },
    cf: { cacheTtl: 3600, cacheEverything: true },
  });
  if (!jwksResponse.ok) throw new Error("OIDC_JWKS_UNAVAILABLE");
  const jwks = await jwksResponse.json();
  const jwk = Array.isArray(jwks.keys) ? jwks.keys.find((key) => key.kid === header.kid) : null;
  if (!jwk) throw new Error("OIDC_SIGNING_KEY_NOT_FOUND");

  const publicKey = await cryptoProvider.subtle.importKey(
    "jwk",
    jwk,
    { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
    false,
    ["verify"],
  );
  const signingInput = new TextEncoder().encode(`${parts[0]}.${parts[1]}`);
  const signature = decodeBase64Url(parts[2]);
  const validSignature = await cryptoProvider.subtle.verify(
    "RSASSA-PKCS1-v1_5",
    publicKey,
    signature,
    signingInput,
  );
  if (!validSignature) throw new Error("OIDC_SIGNATURE_INVALID");

  const nowSeconds = Math.floor(now / 1000);
  if (claims.iss !== GITHUB_OIDC_ISSUER) throw new Error("OIDC_ISSUER_INVALID");
  const audiences = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
  if (!audiences.includes(audience)) throw new Error("OIDC_AUDIENCE_INVALID");
  if (!Number.isFinite(claims.exp) || claims.exp <= nowSeconds) throw new Error("OIDC_TOKEN_EXPIRED");
  if (Number.isFinite(claims.nbf) && claims.nbf > nowSeconds + 60) throw new Error("OIDC_TOKEN_NOT_ACTIVE");
  if (Number.isFinite(claims.iat) && claims.iat > nowSeconds + 60) throw new Error("OIDC_TOKEN_ISSUED_IN_FUTURE");

  if (claims.repository !== repository || String(claims.repository_id) !== String(repositoryId)) {
    throw new Error("OIDC_REPOSITORY_INVALID");
  }
  if (claims.repository_owner !== owner || String(claims.repository_owner_id) !== String(ownerId)) {
    throw new Error("OIDC_OWNER_INVALID");
  }
  const workflowPrefix = `${repository}/${workflowFile}@refs/heads/`;
  if (typeof claims.workflow_ref !== "string" || !claims.workflow_ref.startsWith(workflowPrefix)) {
    throw new Error("OIDC_WORKFLOW_INVALID");
  }
  const allowedScheduledEvent = new Set(["schedule", "workflow_dispatch"]).has(claims.event_name);
  const allowedBranchTest = claims.event_name === "push" &&
    claims.ref === "refs/heads/feat/cloudflare-top10-monitor-20261228";
  if (!allowedScheduledEvent && !allowedBranchTest) {
    throw new Error("OIDC_EVENT_INVALID");
  }
  if (typeof claims.sub !== "string" || !claims.sub.startsWith(`repo:${repository}:`)) {
    throw new Error("OIDC_SUBJECT_INVALID");
  }

  return claims;
}