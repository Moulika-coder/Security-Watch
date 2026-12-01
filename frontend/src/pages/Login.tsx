import { type FormEvent, useState } from "react";
import { useAuth } from "../context/auth";
import { useAction } from "../hooks/useApi";
import { Button, Card, Field, Input, Notice } from "../components/ui";
import { Icon, type IconName, Logo } from "../components/icons";

const FEATURES: { icon: IconName; title: string; text: string }[] = [
  { icon: "home", title: "Home security", text: "Unrecognised people at night, covered faces, and things leaving the house." },
  { icon: "bag", title: "Shop theft", text: "Possible concealment of products, with a recorded clip to review." },
  { icon: "activity", title: "Fall alerts", text: "Notices when someone falls and stays down." },
];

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
    <main className="mx-auto grid min-h-screen max-w-(--layout-content-max) items-center gap-12 px-6 py-10 lg:grid-cols-[1.2fr_1fr]">
      <div className="animate-rise">
        <div className="mb-8 flex items-center gap-4">
          <Logo className="size-14" />
          <span className="text-xl font-bold">Security Watch</span>
        </div>
        <h1 className="max-w-xl text-4xl leading-tight font-bold sm:text-5xl">
          Keep watch over the places{" "}
          <span className="bg-linear-to-r from-primary to-accent bg-clip-text text-transparent">that matter.</span>
        </h1>
        <p className="mt-4 max-w-lg text-text-muted">
          Camera monitoring that runs on your own computer, saves evidence clips and emails you when something needs a
          look.
        </p>
        <ul className="mt-8 grid max-w-xl gap-4">
          {FEATURES.map((feature) => (
            <li key={feature.title} className="flex items-start gap-4">
              <span className="inline-flex size-10 shrink-0 items-center justify-center rounded-md bg-primary-soft text-primary">
                <Icon name={feature.icon} />
              </span>
              <span>
                <span className="block font-semibold">{feature.title}</span>
                <span className="block text-sm text-text-muted">{feature.text}</span>
              </span>
            </li>
          ))}
        </ul>
      </div>

      <Card className="w-full max-w-md justify-self-center !p-8 !shadow-lg">
        <h2 className="text-xl font-bold">Welcome back</h2>
        <p className="mt-1 mb-6 text-sm text-text-muted">Sign in to monitor and respond to alerts.</p>
        <form onSubmit={submit} className="space-y-4">
          <Field label="Email">
            <Input
              type="email"
              autoComplete="username"
              placeholder="you@example.com"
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
            {!busy && <Icon name="arrow" className="size-4" />}
          </Button>
        </form>
        <p className="mt-6 flex items-center gap-2 text-xs text-text-muted">
          <Icon name="shield" className="size-4" />
          Your video is processed on this computer.
        </p>
      </Card>
    </main>
  );
}
