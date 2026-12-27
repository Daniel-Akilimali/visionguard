import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Dialog, Field, Loading, PageHead, Panel, Problem, Table, useToast } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, dateTime, ROLE_NAMES } from "../lib/format";
import type { Member } from "../lib/types";

interface Invite { id: string; email: string; role: string; expires_at: string }
const ROLE_HELP: Record<string, string> = { admin: "Everything, including team and profiles", operator: "Runs sessions, manages devices, exports reports", reviewer: "Reviews events, writes notes, exports reports", viewer: "Read only" };
const Roles = () => <>{Object.entries(ROLE_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</>;
export default function Team() {
  const { me } = useAuth(), client = useQueryClient(), toast = useToast(), [inviting, setInviting] = useState(false), [role, setRole] = useState("reviewer"), [link, setLink] = useState("");
  const members = useQuery({ queryKey: ["members"], queryFn: () => api.get<Member[]>("/api/organisation/members") }), invites = useQuery({ queryKey: ["invites"], queryFn: () => api.get<Invite[]>("/api/organisation/invitations") });
  const fail = (e: Error) => toast(e.message, "red"), reload = () => { client.invalidateQueries({ queryKey: ["members"] }); client.invalidateQueries({ queryKey: ["invites"] }); };
  const update = useMutation({ mutationFn: ({ id, ...b }: { id: string; role?: string; active?: boolean }) => api.patch(`/api/organisation/members/${id}`, b), onSuccess: () => { toast("Member updated"); reload(); }, onError: (e) => { fail(e); reload(); } });
  const invite = useMutation({ mutationFn: (email: string) => api.post<{ token: string }>("/api/organisation/invitations", { email, role }), onSuccess: (r) => { setLink(`${location.origin}/#invite=${r.token}`); reload(); }, onError: fail });
  const revoke = useMutation({ mutationFn: (id: string) => api.del(`/api/organisation/invitations/${id}`), onSuccess: () => { toast("Invitation withdrawn"); reload(); }, onError: fail });
  if (members.error) return <Problem error={members.error} retry={members.refetch} />;
  if (!members.data) return <Loading />;
  return <>
    <PageHead title="Team"><Button kind="primary" onClick={() => { setLink(""); setInviting(true); }}>Invite someone</Button></PageHead>
    <div className="grid gap-5"><Panel flush><Table head={["Name", "Role", "Last sign-in", ""]}>{members.data.map((m) => <tr key={m.id} className={m.active ? "" : "opacity-60"}><td><p className="font-medium">{m.name}{m.id === me?.id && " (you)"}</p><p className="text-[13px] text-mute">{m.email}</p></td>
      <td><select aria-label={`Role of ${m.name}`} className="control w-auto py-1.5" value={m.role} disabled={!m.active || m.id === me?.id} onChange={(e) => update.mutate({ id: m.id, role: e.target.value })}><Roles /></select></td><td className="whitespace-nowrap text-soft">{ago(m.last_login_at)}</td>
      <td className="text-right">{m.id !== me?.id && <Button kind="quiet" onClick={() => update.mutate({ id: m.id, active: !m.active })}>{m.active ? "Deactivate" : "Reactivate"}</Button>}</td></tr>)}</Table></Panel>
      {!!invites.data?.length && <Panel title="Waiting to join" flush><Table head={["Email", "Role", "Expires", ""]}>{invites.data.map((i) => <tr key={i.id}><td>{i.email}</td><td>{ROLE_NAMES[i.role]}</td><td className="text-soft">{dateTime(i.expires_at)}</td><td className="text-right"><Button kind="quiet" onClick={() => revoke.mutate(i.id)}>Withdraw</Button></td></tr>)}</Table></Panel>}</div>
    {inviting && <Dialog title="Invite someone" onClose={() => setInviting(false)}>{link ? <div className="grid gap-4"><p className="text-soft">Send this link to the person. It works once, for that email address, for 7 days. It is not shown again.</p><p className="select-all rounded-md bg-navy p-3 text-sm wrap-anywhere">{link}</p><Button kind="primary" className="justify-self-end" onClick={async () => { await navigator.clipboard.writeText(link); toast("Link copied"); }}>Copy link</Button></div>
      : <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); invite.mutate(String(new FormData(e.currentTarget).get("email"))); }}><Field label="Email"><input name="email" type="email" className="control" required /></Field><Field label="Role" hint={ROLE_HELP[role]}><select className="control" value={role} onChange={(e) => setRole(e.target.value)}><Roles /></select></Field><Button type="submit" kind="primary" className="justify-self-end" busy={invite.isPending}>Create invitation link</Button></form>}</Dialog>}
  </>;
}
