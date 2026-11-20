import { percent } from "../features/days/formatting";
import { kcalBySource } from "../features/meals/foodSources";
import type { Meal } from "../types/meal";

interface SourceBreakdownProps {
  readonly meals: readonly Meal[];
}

/** How much of the day's food was read off a label, weighed or guessed. */
export const SourceBreakdown = ({ meals }: SourceBreakdownProps) => {
  const shares = kcalBySource(meals);
  const total = shares.reduce((sum, share) => sum + share.kcal, 0);
  // Nothing to say when no food has an origin yet.
  if (total === 0 || shares.every((share) => share.key === "unknown")) {
    return null;
  }

  return (
    <div className="source-breakdown">
      <p className="source-breakdown__label">De dónde salen las kcal</p>
      <div className="zone-bar__track" role="img" aria-label={shares
        .map((share) => `${share.label} ${percent(share.kcal, total)} %`)
        .join(", ")}>
        {shares.map((share) => (
          <span
            key={share.key}
            className={`zone-bar__part food-origin-bar--${share.key}`}
            style={{ flexGrow: share.kcal }}
          />
        ))}
      </div>
      <ul className="zone-bar__legend">
        {shares.map((share) => (
          <li key={share.key}>
            <span className={`zone-bar__dot food-origin-bar--${share.key}`} aria-hidden="true" />
            {share.label} {percent(share.kcal, total)} %
          </li>
        ))}
      </ul>
    </div>
  );
};
