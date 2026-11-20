import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import axios from "axios";

import {
  deleteProduct,
  getProducts,
  updateProduct,
  type Product,
  type ProductChanges,
} from "../api/productsApi";
import { formatOneDecimal } from "../features/days/formatting";
import { getMealErrorMessage } from "../features/meals/mealErrors";

const productsKey = (query: string) => ["products", query] as const;

const fieldText = (value: number): string => String(value).replace(".", ",");

const toChanges = (product: Product): ProductChanges => ({
  name: product.name,
  brand: product.brand ?? "",
  unit: product.unit,
  kcal: fieldText(product.kcal),
  proteinG: fieldText(product.proteinG),
  fatG: fieldText(product.fatG),
  carbohydratesG: fieldText(product.carbohydratesG),
});

const isAmount = (value: string): boolean => {
  const number = Number(value.trim().replace(",", "."));
  return value.trim() !== "" && Number.isFinite(number) && number >= 0 && number <= 900;
};

const errorMessage = (error: unknown): string =>
  axios.isAxiosError(error) && error.response?.status === 409
    ? "Ya hay un producto con ese nombre y esa marca."
    : getMealErrorMessage(error);

const NUMBER_FIELDS = [
  ["kcal", "Kcal"],
  ["proteinG", "Proteína (g)"],
  ["fatG", "Grasa (g)"],
  ["carbohydratesG", "Hidratos (g)"],
] as const;

export const ProductsPage = () => {
  const queryClient = useQueryClient();
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState<ProductChanges | null>(null);
  const [error, setError] = useState<string | null>(null);

  const products = useQuery({ queryKey: productsKey(query), queryFn: () => getProducts(query) });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["products"] });
  const save = useMutation({ mutationFn: updateProduct, onSuccess: refresh });
  const remove = useMutation({ mutationFn: deleteProduct, onSuccess: refresh });

  const startEditing = (product: Product) => {
    setError(null);
    setEditing(product.id);
    setDraft(toChanges(product));
  };

  const onSave = async (productId: string) => {
    if (!draft) {
      return;
    }
    if (!draft.name.trim() || NUMBER_FIELDS.some(([field]) => !isAmount(draft[field]))) {
      setError("Revisa el nombre y las cifras: números entre 0 y 900, por 100 g o ml.");
      return;
    }
    setError(null);
    try {
      await save.mutateAsync({ productId, changes: draft });
      setEditing(null);
      setDraft(null);
    } catch (failure) {
      setError(errorMessage(failure));
    }
  };

  const onDelete = async (product: Product) => {
    const name = product.brand ? `${product.name} (${product.brand})` : product.name;
    if (!window.confirm(`¿Borrar «${name}»? Las comidas ya apuntadas no cambian.`)) {
      return;
    }
    setError(null);
    try {
      await remove.mutateAsync(product.id);
    } catch (failure) {
      setError(errorMessage(failure));
    }
  };

  const list = products.data ?? [];

  return (
    <section className="add-meal">
      <div className="container add-meal__content products">
        <div className="add-meal__heading">
          <p className="eyebrow">
            <span aria-hidden="true">✦</span>
            Productos
          </p>
          <h1>Lo leído de las etiquetas</h1>
          <p>
            Cada vez que Claude apunta un alimento de una etiqueta, se guarda aquí con sus cifras
            por 100 g (o ml), para no tener que leerla otra vez. Corrige lo que esté mal y borra
            los repetidos.
          </p>
        </div>

        <div className="form-field">
          <label className="form-field__label" htmlFor="product-search">
            Buscar por nombre o marca
          </label>
          <input
            className="form-field__input"
            id="product-search"
            type="search"
            placeholder="mostaza, hacendado…"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </div>

        {error ? (
          <p className="auth-form__error" role="alert">
            {error}
          </p>
        ) : null}

        {products.isError ? (
          <p className="auth-form__error" role="alert">
            {getMealErrorMessage(products.error)}
          </p>
        ) : null}

        {products.isSuccess && list.length === 0 ? (
          <p className="dashboard__placeholder">
            {query.trim()
              ? "Ningún producto coincide con la búsqueda."
              : "Todavía no hay productos: aparecen cuando se apunta un alimento de una etiqueta."}
          </p>
        ) : null}

        {list.length > 0 ? (
          <table className="products__table">
            <thead>
              <tr>
                <th scope="col">Producto</th>
                <th scope="col">Marca</th>
                <th scope="col">Kcal</th>
                <th scope="col">Proteína</th>
                <th scope="col">Grasa</th>
                <th scope="col">Hidratos</th>
                <th scope="col">
                  <span className="visually-hidden">Acciones</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {list.map((product) =>
                editing === product.id && draft ? (
                  <tr key={product.id} className="products__row products__row--editing">
                    <td data-label="Producto">
                      <input
                        className="form-field__input"
                        aria-label="Nombre"
                        value={draft.name}
                        onChange={(event) => setDraft({ ...draft, name: event.target.value })}
                      />
                      <select
                        className="form-field__input"
                        aria-label="Por 100 de"
                        value={draft.unit}
                        onChange={(event) => setDraft({ ...draft, unit: event.target.value })}
                      >
                        <option value="g">por 100 g</option>
                        <option value="ml">por 100 ml</option>
                      </select>
                    </td>
                    <td data-label="Marca">
                      <input
                        className="form-field__input"
                        aria-label="Marca"
                        value={draft.brand}
                        onChange={(event) => setDraft({ ...draft, brand: event.target.value })}
                      />
                    </td>
                    {NUMBER_FIELDS.map(([field, label]) => (
                      <td key={field} data-label={label}>
                        <input
                          className="form-field__input"
                          aria-label={label}
                          inputMode="decimal"
                          value={draft[field]}
                          onChange={(event) =>
                            setDraft({ ...draft, [field]: event.target.value })
                          }
                        />
                      </td>
                    ))}
                    <td className="products__actions">
                      <button
                        className="button button--primary button--small"
                        type="button"
                        onClick={() => void onSave(product.id)}
                        disabled={save.isPending}
                      >
                        {save.isPending ? "Guardando…" : "Guardar"}
                      </button>
                      <button
                        className="meal-card__edit"
                        type="button"
                        onClick={() => {
                          setEditing(null);
                          setDraft(null);
                          setError(null);
                        }}
                      >
                        Cancelar
                      </button>
                    </td>
                  </tr>
                ) : (
                  <tr key={product.id} className="products__row">
                    <td data-label="Producto">
                      <strong>{product.name}</strong>
                      <span className="products__unit">por 100 {product.unit}</span>
                    </td>
                    <td data-label="Marca">{product.brand ?? "—"}</td>
                    <td data-label="Kcal">{formatOneDecimal(product.kcal)}</td>
                    <td data-label="Proteína">{formatOneDecimal(product.proteinG)} g</td>
                    <td data-label="Grasa">{formatOneDecimal(product.fatG)} g</td>
                    <td data-label="Hidratos">{formatOneDecimal(product.carbohydratesG)} g</td>
                    <td className="products__actions">
                      <button
                        className="meal-card__edit"
                        type="button"
                        onClick={() => startEditing(product)}
                      >
                        Editar
                      </button>
                      <button
                        className="meal-card__delete"
                        type="button"
                        onClick={() => void onDelete(product)}
                        disabled={remove.isPending}
                      >
                        {remove.isPending && remove.variables === product.id
                          ? "Borrando…"
                          : "Borrar"}
                      </button>
                    </td>
                  </tr>
                ),
              )}
            </tbody>
          </table>
        ) : null}
      </div>
    </section>
  );
};
