/**
 * The same arithmetic the server applies, run while the fields are being typed.
 *
 * Mirrors `app/services/nutrition_check.py`. The server has the last word, but
 * an item whose energy contradicts its own macronutrients is worth catching in
 * the form, where it can still be fixed, rather than after it has been saved.
 */
import { parseAmount } from "../../schemas/mealSchema";

const KCAL_PER_PROTEIN_G = 4;
const KCAL_PER_CARBOHYDRATE_G = 4;
const KCAL_PER_FAT_G = 9;
const KCAL_PER_ALCOHOL_G = 7;

const TOLERANCE_RATIO = 0.1;
const TOLERANCE_KCAL = 25;

interface AmountFields {
  readonly kcal: string;
  readonly protein_g: string;
  readonly fat_g: string;
  readonly carbohydrates_g: string;
  readonly alcohol_g: string;
}

/** A blank field means none, which is how the form treats an untouched amount. */
const amount = (value: string): number => {
  const parsed = parseAmount(value);

  return Number.isFinite(parsed) ? parsed : 0;
};

export const kcalFromMacros = (item: AmountFields): number =>
  Math.round(
    amount(item.protein_g) * KCAL_PER_PROTEIN_G +
      amount(item.carbohydrates_g) * KCAL_PER_CARBOHYDRATE_G +
      amount(item.fat_g) * KCAL_PER_FAT_G +
      amount(item.alcohol_g) * KCAL_PER_ALCOHOL_G,
  );

/** Nothing to say until the energy has been filled in at all. */
export const macrosDisagree = (item: AmountFields): boolean => {
  const declared = amount(item.kcal);
  const fromMacros = kcalFromMacros(item);
  if (fromMacros === 0 && declared === 0) {
    return false;
  }

  const gap = Math.abs(fromMacros - declared);
  if (gap <= TOLERANCE_KCAL) {
    return false;
  }

  const reference = Math.max(fromMacros, declared);

  return reference > 0 && gap / reference > TOLERANCE_RATIO;
};
