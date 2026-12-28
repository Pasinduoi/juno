const bytes = (text: string) => Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const text = (buffer: ArrayBuffer) => btoa(String.fromCharCode(...new Uint8Array(buffer))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" && data.detail !== "Not allowed" ? data.detail : "Juno didn't let this device in.");
  return data as T;
}

type Named = { id: string; type: "public-key" };
/* eslint-disable @typescript-eslint/no-explicit-any -- the browser's own JSON shapes */
interface Asked { key: string; options: any }
const ids = (list: Named[] = []) => list.map((c) => ({ type: c.type, id: bytes(c.id) }));

/** Face ID, fingerprint or PIN. Gives the secret for this visit, which is only ever held by the open page. */
export async function signIn(): Promise<string> {
  const { key, options } = await post<Asked>("/api/sign-in", {});
  const found = await navigator.credentials.get({ publicKey: { ...options, challenge: bytes(options.challenge), allowCredentials: ids(options.allowCredentials) } }) as PublicKeyCredential;
  const r = found.response as AuthenticatorAssertionResponse;
  const credential = {
    id: found.id, rawId: text(found.rawId), type: found.type, clientExtensionResults: {},
    response: { clientDataJSON: text(r.clientDataJSON), authenticatorData: text(r.authenticatorData), signature: text(r.signature), userHandle: r.userHandle ? text(r.userHandle) : null },
  };
  return (await post<{ token: string }>("/api/signed-in", { key, credential })).token;
}

export async function pair(code: string, name: string): Promise<string> {
  const { key, options } = await post<Asked>("/api/pair", { code, name });
  const made = await navigator.credentials.create({
    publicKey: { ...options, challenge: bytes(options.challenge), user: { ...options.user, id: bytes(options.user.id) }, excludeCredentials: ids(options.excludeCredentials) },
  }) as PublicKeyCredential;
  const r = made.response as AuthenticatorAttestationResponse;
  const credential = {
    id: made.id, rawId: text(made.rawId), type: made.type, clientExtensionResults: {},
    response: { clientDataJSON: text(r.clientDataJSON), attestationObject: text(r.attestationObject) },
  };
  return (await post<{ token: string }>("/api/paired", { key, credential })).token;
}
