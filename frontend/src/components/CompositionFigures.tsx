import { Fragment } from "react";

import type { WeighIn } from "../api/dayExtrasApi";
import {
  COMPOSITION_GROUPS,
  SCALE_MODE_LABELS,
  formatFigure,
} from "../features/weight/composition";

/** Every figure the scale gave, grouped as one reads it; empty groups are left out. */
export const CompositionFigures = ({ entry }: { readonly entry: WeighIn }) => {
  const groups = COMPOSITION_GROUPS.map((group) => ({
    title: group.title,
    figures: group.fields.flatMap((field) => {
      const value = entry[field.key];
      return value === null ? [] : [{ field, value }];
    }),
  })).filter((group) => group.figures.length > 0);

  return (
    <div className="scale-figures">
      {entry.scaleMode ? (
        <p className="scale-figures__mode">
          <span className={entry.scaleMode === "athlete" ? "tag tag--warning" : "tag tag--plain"}>
            {SCALE_MODE_LABELS[entry.scaleMode]}
          </span>
          {entry.scaleMode === "athlete"
            ? " La grasa y el músculo no se comparan con los del modo normal."
            : null}
        </p>
      ) : null}
      {groups.map((group) => (
        <section className="scale-figures__group" key={group.title}>
          <h3>{group.title}</h3>
          <dl>
            {group.figures.map(({ field, value }) => (
              <Fragment key={field.key}>
                <dt>{field.label}</dt>
                <dd>{formatFigure(field, value)}</dd>
              </Fragment>
            ))}
          </dl>
        </section>
      ))}
    </div>
  );
};
