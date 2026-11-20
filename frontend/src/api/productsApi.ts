import { z } from "zod";

import { httpClient } from "./httpClient";

const productSchema = z
  .object({
    id: z.string().uuid(),
    name: z.string(),
    brand: z.string().nullable(),
    unit: z.string(),
    kcal: z.string(),
    protein_g: z.string(),
    fat_g: z.string(),
    carbohydrates_g: z.string(),
    alcohol_g: z.string(),
  })
  .passthrough();

export interface Product {
  readonly id: string;
  readonly name: string;
  readonly brand: string | null;
  /** "g" or "ml": the figures are per 100 of it. */
  readonly unit: string;
  readonly kcal: number;
  readonly proteinG: number;
  readonly fatG: number;
  readonly carbohydratesG: number;
}

export interface ProductChanges {
  readonly name: string;
  readonly brand: string;
  readonly unit: string;
  readonly kcal: string;
  readonly proteinG: string;
  readonly fatG: string;
  readonly carbohydratesG: string;
}

const toProduct = (data: unknown): Product => {
  const product = productSchema.parse(data);
  return {
    id: product.id,
    name: product.name,
    brand: product.brand,
    unit: product.unit,
    kcal: Number(product.kcal),
    proteinG: Number(product.protein_g),
    fatG: Number(product.fat_g),
    carbohydratesG: Number(product.carbohydrates_g),
  };
};

const amount = (value: string): string => Number(value.trim().replace(",", ".")).toFixed(2);

export const getProducts = async (query: string): Promise<Product[]> => {
  const response = await httpClient.get<unknown>("/products", {
    params: query.trim() ? { q: query.trim() } : {},
  });
  return z.array(z.unknown()).parse(response.data).map(toProduct);
};

export const updateProduct = async ({
  productId,
  changes,
}: {
  readonly productId: string;
  readonly changes: ProductChanges;
}): Promise<Product> =>
  toProduct(
    (
      await httpClient.patch<unknown>(`/products/${productId}`, {
        name: changes.name.trim(),
        brand: changes.brand.trim() || null,
        unit: changes.unit,
        kcal: amount(changes.kcal),
        protein_g: amount(changes.proteinG),
        fat_g: amount(changes.fatG),
        carbohydrates_g: amount(changes.carbohydratesG),
      })
    ).data,
  );

export const deleteProduct = async (productId: string): Promise<void> => {
  await httpClient.delete(`/products/${productId}`);
};
