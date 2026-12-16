import clsx from "clsx";
import { BarChart3, Compass, Library, PlayCircle, RefreshCw, Sparkles, type LucideIcon } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import Modal from "./Modal";

const SEEN_KEY = "tutorialSeen";
const OPEN_EVENT = "open-tutorial";

/** Show the tutorial again (used by the Settings page). */
export const openTutorial = () => window.dispatchEvent(new Event(OPEN_EVENT));

const STEPS: { icon: LucideIcon; title: string; text: string; points: string[] }[] = [
  {
    icon: Sparkles,
    title: "Welcome to Anime Tracker",
    text: "Keep track of everything you watch, sort it your way and find what to watch next.",
    points: ["This quick tour takes under a minute.", "You can skip it and replay it later from Settings."],
  },
  {
    icon: Compass,
    title: "Explore anime",
    text: "Browse what's trending, airing this season, coming soon or top rated.",
    points: [
      "Filter by genre, tag, season, format, score, episode count or studio.",
      "Press + on any card to add it with a status and your own lists.",
      "Use “Select multiple” to add many at once.",
    ],
  },
  {
    icon: Library,
    title: "Organise your library",
    text: "Every anime has a status: Watching, Completed, Plan to watch, On hold or Dropped.",
    points: [
      "Create custom lists like “Comfort watches” or “Isekai”. An anime can be in several.",
      "Press +1 when you finish an episode.",
      "Add a score and notes to any title.",
    ],
  },
  {
    icon: PlayCircle,
    title: "Sync with Stremio",
    text: "Connect Stremio once and your progress updates by itself as you watch.",
    points: [
      "Open Integrations and press “Sign in with Stremio”. No password is shared with us.",
      "Anything we can't identify waits under “Needs matching” for you to link once.",
    ],
  },
  {
    icon: RefreshCw,
    title: "AniList and MyAnimeList",
    text: "Already have a list somewhere else? Bring it with you.",
    points: [
      "Connect either account on the Integrations page to import your list.",
      "After that, your progress and scores are sent back to it automatically.",
    ],
  },
  {
    icon: BarChart3,
    title: "Stats and recommendations",
    text: "See how much you watch and get suggestions that match your taste.",
    points: [
      "Stats shows episodes, hours and completed anime by month, year or all time.",
      "Home recommends anime based on what you've watched and rated.",
    ],
  },
];

function wasSeen(): boolean {
  try {
    return localStorage.getItem(SEEN_KEY) === "1";
  } catch {
    return false; // storage blocked: show it, it can still be skipped
  }
}

/** First-visit walkthrough. Remembered per browser once skipped or finished. */
export default function Tutorial() {
  const [open, setOpen] = useState(() => !wasSeen());
  const [step, setStep] = useState(0);

  useEffect(() => {
    const show = () => {
      setStep(0);
      setOpen(true);
    };
    window.addEventListener(OPEN_EVENT, show);
    return () => window.removeEventListener(OPEN_EVENT, show);
  }, []);

  const close = useCallback(() => {
    setOpen(false);
    try {
      localStorage.setItem(SEEN_KEY, "1");
    } catch {
      /* ignore */
    }
  }, []);

  if (!open) return null;
  const { icon: Icon, title, text, points } = STEPS[step];
  const last = step === STEPS.length - 1;

  return (
    <Modal title={title} onClose={close}>
      <div className="flex flex-col gap-4 sm:flex-row">
        <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-2xl bg-accent/15 text-violet-300">
          <Icon size={30} />
        </div>
        <div className="min-h-40 flex-1">
          <p className="text-sm text-zinc-200">{text}</p>
          <ul className="mt-3 list-disc space-y-1.5 pl-5 text-sm text-ink-300">
            {points.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
      </div>

      <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
        <button className="btn-ghost" onClick={close}>
          Skip tutorial
        </button>
        <div className="order-first flex w-full justify-center gap-1.5 sm:order-none sm:w-auto" aria-label={`Step ${step + 1} of ${STEPS.length}`}>
          {STEPS.map((s, i) => (
            <button
              key={s.title}
              aria-label={`Go to step ${i + 1}`}
              onClick={() => setStep(i)}
              className={clsx("h-2 rounded-full transition-all", i === step ? "w-5 bg-accent" : "w-2 bg-ink-600")}
            />
          ))}
        </div>
        <div className="flex gap-2">
          {step > 0 && (
            <button className="btn-outline" onClick={() => setStep(step - 1)}>
              Back
            </button>
          )}
          <button className="btn-primary" onClick={() => (last ? close() : setStep(step + 1))}>
            {last ? "Get started" : "Next"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
