import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Brand } from "../components/Layout";
import { Button, Field } from "../components/ui";
import { signIn } from "../lib/api";
import { useAuth } from "../lib/auth";

export function AuthPage() {
  // The invitation travels in the URL fragment, which browsers never send to servers.
  const invitation = new URLSearchParams(location.hash.slice(1)).get("invite");
  const { setMe } = useAuth();
  const [mode, setMode] = useState<"login" | "register">(invitation ? "register" : "login");
  const [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const { data: options } = useQuery({ queryKey: ["auth-options"], queryFn: async () => (await fetch("/api/auth/options")).json() as Promise<{ registration: boolean }> });
  const register = mode === "register";
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); setBusy(true); setError("");
    const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    try { const me = await signIn(mode, register ? { ...f, invitation } : f); if (invitation) history.replaceState(null, "", "/"); setMe(me); }
    catch (x) { setError((x as Error).message); setBusy(false); }
  }
  return (
    <main className="grid min-h-dvh place-items-center p-4">
      <div className="w-full max-w-md">
        <div className="brackets p-8 sm:p-10">
          <Brand />
          <h1 className="mt-8 text-2xl font-semibold tracking-tight">{invitation ? "Join your organisation" : register ? "Sign up" : "Sign in"}</h1>
          <form className="mt-6 grid gap-4" onSubmit={submit}>
            {register && <Field label="Your name"><input className="control" name="name" required maxLength={120} autoComplete="name" /></Field>}
            {register && !invitation && <Field label="Organisation"><input className="control" name="organisation" required maxLength={120} autoComplete="organization" /></Field>}
            <Field label="Email"><input className="control" name="email" type="email" required autoComplete="email" autoFocus /></Field>
            <Field label="Password" hint={register ? "At least 10 characters" : undefined}><input className="control" name="password" type="password" required minLength={register ? 10 : 1} maxLength={128} autoComplete={register ? "new-password" : "current-password"} /></Field>
            {error && <p role="alert" className="text-high">{error}</p>}
            <Button type="submit" kind="primary" busy={busy} className="mt-1 py-2.5">{register ? "Create account" : "Sign in"}</Button>
          </form>
          {!invitation && options?.registration && <p className="mt-5">{register ? "Already have an account?" : "No account yet?"} <button type="button" className="font-semibold text-signal hover:underline" onClick={() => { setMode(register ? "login" : "register"); setError(""); }}>{register ? "Sign in" : "Sign up"}</button></p>}
        </div>
      </div>
    </main>
  );
}
