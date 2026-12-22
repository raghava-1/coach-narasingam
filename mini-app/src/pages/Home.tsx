import { getTelegramUser } from "../telegram";

export default function Home() {
  const user = getTelegramUser();
  const name = user?.first_name ?? "there";

  return (
    <div className="min-h-screen bg-coach-bg p-6 flex flex-col items-center justify-center">
      <div className="text-center space-y-4">
        <h1 className="text-3xl font-bold text-coach-accent">
          Coach Narasingam
        </h1>
        <p className="text-coach-muted text-lg">
          Yo {name}! Onboarding starts here.
        </p>
        <div className="mt-8 p-4 bg-coach-card rounded-xl">
          <p className="text-coach-muted text-sm">
            Phase 0 -- skeleton is live. Onboarding screens coming in Phase 3.
          </p>
        </div>
      </div>
    </div>
  );
}
