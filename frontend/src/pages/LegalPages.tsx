import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { useMe } from "../hooks/queries";

function Page({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mx-auto max-w-2xl px-4 py-8">
      <h1 className="mb-4 text-2xl font-semibold">{title}</h1>
      <div className="space-y-4 text-sm leading-relaxed text-ink-300">{children}</div>
      <p className="mt-8 text-sm"><Link className="text-violet-300 hover:underline" to="/">Back to Anime Tracker</Link></p>
    </div>
  );
}

const H = ({ children }: { children: ReactNode }) => <h2 className="pt-2 text-base font-semibold text-zinc-100">{children}</h2>;

function Contact() {
  const options = useQuery({ queryKey: ["auth-options"], queryFn: api.authOptions, staleTime: Infinity });
  const address = options.data?.support_email;
  return address ? <a className="text-violet-300 hover:underline" href={`mailto:${address}`}>{address}</a> : <span>the operator of this site</span>;
}

export function PrivacyPage() {
  return (
    <Page title="Privacy policy">
      <H>What we store</H>
      <p>
        Your email address and display name (if you give them), a one-way hash of your password, your library, custom
        lists, scores, notes and watch history, and your settings.
      </p>
      <H>Accounts you connect</H>
      <p>
        If you connect Stremio, AniList or MyAnimeList we store the access token they give us, encrypted. We read your
        watch progress and lists, and update your AniList or MyAnimeList entries with changes you make here. We never see
        your password for those services. If you sign in with Google we receive your name and email address.
      </p>
      <H>Who else is involved</H>
      <p>
        Anime information and images come from AniList. Requests go to Stremio, AniList, MyAnimeList and Google only as
        needed for the features above. Our hosting, network (Cloudflare) and email providers process data to run the
        service. We do not sell your data or show advertising.
      </p>
      <H>Cookies and device storage</H>
      <p>A cookie keeps you signed in. Your browser or app also remembers small display preferences.</p>
      <H>Your choices</H>
      <p>
        You can disconnect any service on the Integrations page, and delete your account and all of its data at any time:
        see <Link className="text-violet-300 hover:underline" to="/delete-account">deleting your account</Link>.
      </p>
      <H>Contact</H>
      <p>Questions about your data: <Contact />.</p>
    </Page>
  );
}

export function DeleteAccountPage() {
  const me = useMe();
  return (
    <Page title="Delete your account">
      <p>
        Sign in, open <b>Settings</b> and press <b>Delete account</b>. Your account, library, lists, watch history and
        stored connections are erased immediately and cannot be recovered.
      </p>
      <p>
        <Link className="btn-primary" to={me.data ? "/settings" : "/login"}>{me.data ? "Open Settings" : "Sign in"}</Link>
      </p>
      <p>If you can’t sign in, write to <Contact /> from the email address on your account.</p>
    </Page>
  );
}
