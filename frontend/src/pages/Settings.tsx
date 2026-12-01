import { type FormEvent, useEffect, useState } from "react";
import { type Role, type User, api } from "../services/api";
import { useAuth } from "../context/auth";
import { useAction, useLoad } from "../hooks/useApi";
import { Badge, Button, Card, Field, Input, Loading, Notice, PageHeader, Select, Textarea } from "../components/ui";

function parseRecipients(text: string): string[] {
  return text
    .split(/[\s,;]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function AlertSettings() {
  const settings = useLoad(() => api.settings(), []);
  const [recipients, setRecipients] = useState("");
  const [escalation, setEscalation] = useState(5);
  const [retention, setRetention] = useState(30);
  const [threshold, setThreshold] = useState(0.363);
  const save = useAction();
  const test = useAction();
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!settings.data) return;
    setRecipients(settings.data.alert_recipients.join("\n"));
    setEscalation(settings.data.escalation_minutes);
    setRetention(settings.data.retention_days);
    setThreshold(settings.data.face_match_threshold);
  }, [settings.data]);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setMessage(null);
    void save.run(async () => {
      await api.saveSettings({
        alert_recipients: parseRecipients(recipients),
        escalation_minutes: escalation,
        retention_days: retention,
        face_match_threshold: threshold,
      });
      setMessage("Saved.");
      settings.reload();
    });
  };

  if (settings.loading && !settings.data) return <Loading />;

  return (
    <Card>
      <h2 className="mb-3 font-medium">Email alerts</h2>
      {settings.error && <Notice>{settings.error}</Notice>}
      <form onSubmit={submit} className="space-y-4">
        <Field label="Alert recipients" hint="One address per line. Recipients cannot see each other.">
          <Textarea rows={3} value={recipients} onChange={(e) => setRecipients(e.target.value)} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Reminder after (minutes)" hint="0 turns reminders off.">
            <Input type="number" min={0} max={240} value={escalation} onChange={(e) => setEscalation(Number(e.target.value))} />
          </Field>
          <Field label="Keep incidents (days)">
            <Input type="number" min={1} max={3650} value={retention} onChange={(e) => setRetention(Number(e.target.value))} />
          </Field>
          <Field label="Face match threshold" hint="Higher means stricter.">
            <Input type="number" min={0} max={1} step="any" value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} />
          </Field>
        </div>
        {save.error && <Notice>{save.error}</Notice>}
        {message && <Notice tone="success">{message}</Notice>}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" disabled={save.busy}>
            Save settings
          </Button>
          <Button
            disabled={test.busy || save.busy}
            onClick={() => {
              setMessage(null);
              void test.run(async () => {
                const sent = await api.testEmail();
                setMessage(`Test email sent to ${sent.sent_to} recipient${sent.sent_to === 1 ? "" : "s"}.`);
              });
            }}
          >
            {test.busy ? "Sending..." : "Send test email"}
          </Button>
        </div>
        {test.error && <Notice>{test.error}</Notice>}
        <p className="text-xs text-text-muted">The test email goes to the saved recipients, so save first.</p>
      </form>
    </Card>
  );
}

function Users() {
  const { user: me } = useAuth();
  const users = useLoad(() => api.users(), []);
  const [form, setForm] = useState({ email: "", full_name: "", password: "", role: "operator" as Role });
  const add = useAction();
  const row = useAction();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void add.run(async () => {
      await api.createUser({ ...form, email: form.email.trim(), full_name: form.full_name.trim() });
      setForm({ email: "", full_name: "", password: "", role: "operator" });
      users.reload();
    });
  };

  const update = (user: User, body: Parameters<typeof api.updateUser>[1]) =>
    row.run(async () => {
      await api.updateUser(user.id, body);
      users.reload();
    });

  return (
    <Card>
      <h2 className="mb-3 font-medium">Users</h2>
      {users.error && <Notice>{users.error}</Notice>}
      {users.data && (
        <ul className="mb-6 divide-y divide-border">
          {users.data.map((u) => (
            <li key={u.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
              <span>
                <span className="block font-medium">{u.full_name}</span>
                <span className="block text-sm text-text-muted">{u.email}</span>
              </span>
              <span className="flex flex-wrap items-center gap-2">
                <Badge tone={u.role === "admin" ? "primary" : "neutral"}>{u.role}</Badge>
                {!u.is_active && <Badge tone="warning">Deactivated</Badge>}
                {u.id !== me?.id && (
                  <>
                    <Button
                      disabled={row.busy}
                      onClick={() => update(u, { role: u.role === "admin" ? "operator" : "admin" })}
                    >
                      Make {u.role === "admin" ? "operator" : "admin"}
                    </Button>
                    <Button disabled={row.busy} onClick={() => update(u, { is_active: !u.is_active })}>
                      {u.is_active ? "Deactivate" : "Reactivate"}
                    </Button>
                  </>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
      {row.error && <Notice>{row.error}</Notice>}
      <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
        <Field label="Full name">
          <Input required value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
        </Field>
        <Field label="Email">
          <Input type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
        </Field>
        <Field label="Temporary password" hint="At least 10 characters.">
          <Input
            type="password"
            autoComplete="new-password"
            required
            minLength={10}
            value={form.password}
            onChange={(e) => setForm({ ...form, password: e.target.value })}
          />
        </Field>
        <Field label="Role">
          <Select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>
            <option value="operator">Operator (respond to alerts)</option>
            <option value="admin">Admin (manage everything)</option>
          </Select>
        </Field>
        {add.error && (
          <div className="sm:col-span-2">
            <Notice>{add.error}</Notice>
          </div>
        )}
        <div className="sm:col-span-2">
          <Button type="submit" variant="primary" disabled={add.busy}>
            Add user
          </Button>
        </div>
      </form>
    </Card>
  );
}

function Password() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const { busy, error, run } = useAction();
  const [done, setDone] = useState(false);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setDone(false);
    void run(async () => {
      await api.changePassword(current, next);
      setCurrent("");
      setNext("");
      setDone(true);
    });
  };

  return (
    <Card>
      <h2 className="mb-3 font-medium">Change my password</h2>
      <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
        <Field label="Current password">
          <Input type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} />
        </Field>
        <Field label="New password" hint="At least 10 characters.">
          <Input type="password" autoComplete="new-password" required minLength={10} value={next} onChange={(e) => setNext(e.target.value)} />
        </Field>
        {error && (
          <div className="sm:col-span-2">
            <Notice>{error}</Notice>
          </div>
        )}
        {done && (
          <div className="sm:col-span-2">
            <Notice tone="success">Password changed.</Notice>
          </div>
        )}
        <div className="sm:col-span-2">
          <Button type="submit" variant="primary" disabled={busy}>
            Change password
          </Button>
        </div>
      </form>
    </Card>
  );
}

export default function Settings() {
  const { user } = useAuth();
  return (
    <>
      <PageHeader title="Settings" subtitle="Alerts, retention and user accounts." />
      <div className="space-y-6">
        {user?.role === "admin" && <AlertSettings />}
        {user?.role === "admin" && <Users />}
        <Password />
      </div>
    </>
  );
}
