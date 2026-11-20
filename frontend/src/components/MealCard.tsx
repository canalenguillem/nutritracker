import { Link } from "react-router-dom";

import {
  formatEnergy,
  formatGrams,
  formatQuantity,
  formatTime,
  getMealTypeLabel,
} from "../features/meals/mealLabels";
import { foodSourceLabels } from "../features/meals/foodSources";
import type { Meal } from "../types/meal";

interface MealCardProps {
  readonly meal: Meal;
  readonly onDelete: (mealId: string) => void;
  readonly isDeleting: boolean;
}

export const MealCard = ({ meal, onDelete, isDeleting }: MealCardProps) => (
  <article className="meal-card">
    <header className="meal-card__header">
      <div>
        <p className="meal-card__type">{getMealTypeLabel(meal.mealType)}</p>
        <p className="meal-card__time">{formatTime(meal.eatenAt)}</p>
      </div>
      <div className="meal-card__energy">
        <strong>{formatEnergy(meal.kcal)}</strong>
        <span>kcal</span>
      </div>
    </header>

    <ul className="meal-card__items">
      {meal.items.map((item) => (
        <li key={item.id}>
          <span className="meal-card__item-name">
            {item.name}
            {item.source ? (
              <span className={`food-origin food-origin--${item.source}`}>
                {foodSourceLabels[item.source]}
                {item.source === "label" && item.brand ? ` · ${item.brand}` : ""}
              </span>
            ) : null}
            {item.macrosDisagree ? (
              <span
                className="meal-card__mismatch"
                title={`Sus macros suman ${formatEnergy(item.kcalFromMacros)} kcal`}
              >
                revisar
              </span>
            ) : null}
          </span>
          <span className="meal-card__item-quantity">
            {formatQuantity(item.quantity, item.unit)}
          </span>
          <span className="meal-card__item-energy">{formatEnergy(item.kcal)} kcal</span>
        </li>
      ))}
    </ul>

    {meal.notes ? <p className="meal-card__notes">{meal.notes}</p> : null}

    <footer className="meal-card__footer">
      <p className="meal-card__macros">
        P {formatGrams(meal.proteinG)} g · C {formatGrams(meal.carbohydratesG)} g · G{" "}
        {formatGrams(meal.fatG)} g
        {meal.alcoholG > 0 ? ` · Alcohol ${formatGrams(meal.alcoholG)} g` : ""}
      </p>
      <div className="meal-card__actions">
        <Link className="meal-card__edit" to={`/meals/${meal.id}/edit`}>
          Editar
        </Link>
        <button
          className="meal-card__delete"
          type="button"
          onClick={() => onDelete(meal.id)}
          disabled={isDeleting}
        >
          {isDeleting ? "Borrando…" : "Borrar"}
        </button>
      </div>
    </footer>
  </article>
);
