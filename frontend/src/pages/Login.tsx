import { type FormEvent, useState } from "react";
import { useAuth } from "../context/auth";
import { useAction } from "../hooks/useApi";
import { Button, Card, Field, Input, Notice } from "../components/ui";

export default function Login() {
  const { signIn } = useAuth();
  const { busy, error, run } = useAction();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(() => signIn(email.trim(), password));
  };

  return (
    <main className="flex min-h-screen items-center justify-center p-4">
      <Card className="w-full max-w-sm">
        <h1 className="mb-1 text-xl font-bold">Security Watch</h1>
        <p className="mb-6 text-sm text-text-muted">Sign in to monitor and respond to alerts.</p>
        <form onSubmit={submit} className="space-y-4">
          <Field label="Email">
            <Input
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </Field>
          <Field label="Password">
            <Input
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </Field>
          {error && <Notice>{error}</Notice>}
          <Button type="submit" variant="primary" className="w-full" disabled={busy}>
            {busy ? "Signing in..." : "Sign in"}
          </Button>
        </form>
      </Card>
    </main>
  );
}
