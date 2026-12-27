import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Field, PageHead, Panel, useToast } from "../components/ui";
import { api, changePassword } from "../lib/api";
import { useAuth } from "../lib/auth";
import type { Org } from "../lib/types";

export default function Settings() {
  const { me, setMe, can } = useAuth(), toast = useToast(), admin = can("org.manage"), [name, setName] = useState(me!.organisation.name), [days, setDays] = useState(me!.organisation.retention_days);
  const fail = (e: Error) => toast(e.message, "red");
  const org = useMutation({ mutationFn: () => api.patch<Org>("/api/organisation", { name, retention_days: days }), onSuccess: (o) => { setMe({ ...me!, organisation: o }); toast("Organisation saved"); }, onError: fail });
  const password = useMutation({ mutationFn: (f: HTMLFormElement) => { const d = new FormData(f); return changePassword(String(d.get("current")), String(d.get("next"))).then(() => f.reset()); }, onSuccess: () => toast("Password changed. Other browsers are signed out"), onError: fail });
  return <><PageHead title="Settings" /><div className="grid max-w-2xl gap-5">
    <Panel title="Organisation"><form onSubmit={(e) => { e.preventDefault(); org.mutate(); }}><fieldset disabled={!admin} className="grid gap-4"><Field label="Name"><input className="control" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></Field>
      <Field label="Keep session data for (days)" hint="Older sessions, their events and notes are deleted permanently."><input type="number" className="control" required min={1} max={3650} value={Number.isNaN(days) ? "" : days} onChange={(e) => setDays(e.target.valueAsNumber)} /></Field>{admin && <Button type="submit" kind="primary" className="justify-self-start" busy={org.isPending}>Save organisation</Button>}</fieldset></form></Panel>
    <Panel title="Change password"><form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); password.mutate(e.currentTarget); }}><input type="email" autoComplete="username" value={me!.email} readOnly hidden /><Field label="Current password"><input name="current" type="password" className="control" required autoComplete="current-password" /></Field><Field label="New password" hint="At least 10 characters"><input name="next" type="password" className="control" required minLength={10} maxLength={128} autoComplete="new-password" /></Field><Button type="submit" className="justify-self-start" busy={password.isPending}>Change password</Button></form></Panel>
    <Panel title="What is stored"><ul className="grid list-disc gap-1.5 pl-5 text-soft"><li>Session details, observation type, time, length and measured angles.</li><li>Reviewer decisions and notes, and an audit log.</li><li>No video, no images, no face identities and no emotion estimates.</li></ul></Panel></div></>;
}
