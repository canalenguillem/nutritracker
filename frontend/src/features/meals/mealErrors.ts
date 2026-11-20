import axios from "axios";
import { ZodError } from "zod";

const GENERIC_MESSAGE = "No se pudo completar la operación. Inténtalo de nuevo.";

/** Codes the API names explicitly, where the status alone is not enough. */
const messagesByCode: Readonly<Record<string, string>> = {
  IMAGE_TOO_LARGE: "La foto pesa demasiado. Prueba con una imagen más pequeña.",
  INVALID_IMAGE: "El archivo no es una imagen JPEG, PNG o WebP.",
  AI_NOT_CONFIGURED:
    "No hay ninguna IA configurada. Añade la clave de un proveedor en tu perfil, o introduce los valores a mano.",
  AI_KEY_REJECTED: "El proveedor de IA no acepta la clave. Revísala en tu perfil.",
  AI_KEY_MISSING: "Guarda antes una clave de ese proveedor para poder usarlo por defecto.",
  AI_NO_CREDIT:
    "La cuenta del proveedor de IA se ha quedado sin saldo. Recárgala o elige otra IA en tu perfil.",
  AI_RATE_LIMITED: "El proveedor de IA está limitando las peticiones. Prueba dentro de un minuto.",
  AI_MODEL_NOT_FOUND: "El proveedor de IA no conoce el modelo elegido. Revísalo en tu perfil.",
  AI_REFUSED: "La IA no ha querido responder a esta petición.",
  AI_UNAVAILABLE: "No se pudo contactar con el proveedor de IA. Inténtalo más tarde.",
  AI_ANALYSIS_FAILED: "No se pudo estimar la comida. Prueba a describirla de otra forma.",
  WEEK_REVIEW_FAILED: "No se pudo hacer el resumen de la semana. Inténtalo de nuevo.",
};

const messagesByStatus: Readonly<Record<number, string>> = {
  401: "Tu sesión ha caducado. Vuelve a iniciar sesión.",
  403: "No tienes acceso a este contenido.",
  404: "Este registro ya no existe.",
  422: "Revisa los datos introducidos.",
  429: "Has hecho demasiadas peticiones seguidas. Espera un momento.",
  502: "El servicio de IA no respondió bien. Inténtalo de nuevo.",
  503: "El servicio no está disponible ahora mismo. Inténtalo más tarde.",
};

export const getMealErrorMessage = (error: unknown): string => {
  if (error instanceof ZodError) {
    return "El servicio respondió con un formato inesperado.";
  }

  if (axios.isAxiosError(error)) {
    if (error.code === "ECONNABORTED") {
      return "La IA tardó más de lo esperado. Inténtalo de nuevo.";
    }

    if (!error.response) {
      return "No se pudo conectar con el servicio en este momento.";
    }

    const code = (error.response.data as { error?: { code?: string } } | undefined)?.error?.code;
    if (code && messagesByCode[code]) {
      return messagesByCode[code] as string;
    }

    return messagesByStatus[error.response.status] ?? GENERIC_MESSAGE;
  }

  return GENERIC_MESSAGE;
};
