import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Button, cx, Dialog, Empty, Field, Loading, PageHead, Panel, Problem, Table, useToast } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, clock } from "../lib/format";
import { useLiveMessages } from "../lib/live";
import type { Device } from "../lib/types";

export default function Devices() {
  const { can } = useAuth(), client = useQueryClient(), toast = useToast(), manage = can("devices.manage");
  const [pairing, setPairing] = useState(false), [editing, setEditing] = useState<Device>(), [removing, setRemoving] = useState<Device>();
  const { data, error, refetch } = useQuery({ queryKey: ["devices"], queryFn: () => api.get<Device[]>("/api/devices"), refetchInterval: 15_000 });
  const done = (text: string) => { toast(text); setEditing(undefined); setRemoving(undefined); client.invalidateQueries({ queryKey: ["devices"] }); }, fail = (e: Error) => toast(e.message, "red");
  const rename = useMutation({ mutationFn: (name: string) => api.patch(`/api/devices/${editing!.id}`, { name }), onSuccess: () => done("Device renamed"), onError: fail });
  const remove = useMutation({ mutationFn: () => api.del(`/api/devices/${removing!.id}`), onSuccess: () => done("Device removed"), onError: fail });
  return <>
    <PageHead title="Devices" sub="Computers running the VisionGuard Agent.">{manage && <Button kind="primary" onClick={() => setPairing(true)}>Pair a device</Button>}</PageHead>
    {error ? <Problem error={error} retry={refetch} /> : !data ? <Loading /> : <Panel flush>{data.length ? <Table head={["Device", "Connection", "Camera", "Waiting to send", "Agent", ""]}>{data.map((d) => (
      <tr key={d.id}><td><p className="font-medium">{d.name}</p><p className="text-[13px] text-mute">{d.platform}</p></td>
        <td className="whitespace-nowrap"><span className={cx("inline-flex items-center gap-2", d.online ? "text-ok" : "text-mute")}><i className="size-2 rounded-full bg-current" />{d.online ? "Online" : `Last seen ${ago(d.last_seen_at)}`}</span></td>
        <td className="whitespace-nowrap text-soft">{!d.online || d.health?.camera_connected == null ? "Off" : d.health.camera_connected ? `On, ${Math.round(d.health.fps ?? 0)} fps` : "Disconnected"}</td><td className="text-soft">{d.online ? `${d.health?.outbox ?? 0} records` : "–"}</td><td className="text-soft">{d.agent_version}</td>
        <td className="whitespace-nowrap text-right">{manage && <><Button kind="quiet" onClick={() => setEditing(d)}>Rename</Button><Button kind="quiet" onClick={() => setRemoving(d)}>Remove</Button></>}</td></tr>))}</Table>
      : <Empty title="No devices yet">Install the VisionGuard Agent on a computer with a webcam, then pair it with a code.</Empty>}</Panel>}
    {pairing && <Pairing onClose={() => setPairing(false)} />}
    {editing && <Dialog title="Rename device" onClose={() => setEditing(undefined)}><form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); rename.mutate(String(new FormData(e.currentTarget).get("name"))); }}><Field label="Name"><input name="name" className="control" required maxLength={120} defaultValue={editing.name} /></Field><Button type="submit" kind="primary" className="justify-self-end" busy={rename.isPending}>Save name</Button></form></Dialog>}
    {removing && <Dialog title={`Remove ${removing.name}?`} onClose={() => setRemoving(undefined)}><p className="text-soft">It loses access immediately, and any running session is marked as interrupted. Recorded events stay until your retention period ends.</p><div className="mt-5 flex justify-end gap-2"><Button onClick={() => setRemoving(undefined)}>Keep device</Button><Button kind="danger" busy={remove.isPending} onClick={() => remove.mutate()}>Remove device</Button></div></Dialog>}
  </>;
}
function Pairing({ onClose }: { onClose: () => void }) {
  const toast = useToast(), [now, setNow] = useState(Date.now());
  const { data, error, mutate } = useMutation({ mutationFn: () => api.post<{ code: string; expires_at: string }>("/api/devices/pairing-code") });
  useEffect(() => { mutate(); const i = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(i); }, [mutate]);
  useLiveMessages((m) => { if (m.type === "device" && m.online) { toast("Device connected"); onClose(); } });
  const left = data ? (new Date(data.expires_at).getTime() - now) / 1000 : 0;
  return <Dialog title="Pair a device" onClose={onClose}>{error ? <Problem error={error} retry={mutate} /> : !data ? <Loading /> : <>
    <ol className="grid list-decimal gap-2 pl-5 text-soft"><li>Open VisionGuard Agent on the computer.</li><li>Select the connection button at the top right.</li><li>Enter this server address and code.</li></ol>
    <dl className="mt-5 grid gap-4"><div><dt className="text-sm text-mute">Server address</dt><dd className="select-all wrap-anywhere">{location.origin}</dd></div>
      <div><dt className="text-sm text-mute">Pairing code</dt><dd className={cx("select-all text-4xl font-semibold tracking-wider", left <= 0 && "text-mute line-through")}>{data.code}</dd></div></dl>
    <div className="mt-5 flex items-center justify-between">{left > 0 ? <p className="text-mute">Works once. Expires in {clock(left).slice(3)}</p> : <><p className="text-warn">This code has expired.</p><Button kind="primary" onClick={() => mutate()}>New code</Button></>}</div></>}</Dialog>;
}
