import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import axios from "axios";
import { Link, useSearchParams } from "react-router-dom";

import { answerConnectRequest, fetchConnectRequest } from "../api/connectorApi";
import { PageLoader } from "../components/PageLoader";

const EXPIRED_MESSAGE =
  "Esta petición ya no vale: ha caducado o no se reconoce. Vuelve a conectar NutriTrack desde Claude.";

const describeError = (error: unknown): string => {
  if (axios.isAxiosError(error) && error.response?.status === 400) {
    return EXPIRED_MESSAGE;
  }
  return "No se ha podido completar la conexión. Inténtalo de nuevo desde Claude.";
};

/** Where an AI assistant asks to read and write the diary, and the person says yes or no. */
export const ConnectClaudePage = () => {
  const [searchParams] = useSearchParams();
  const request = searchParams.get("req") ?? "";
  const [answerError, setAnswerError] = useState<string | null>(null);
  const [isAnswering, setIsAnswering] = useState(false);

  const described = useQuery({
    queryKey: ["connector", "request", request],
    queryFn: () => fetchConnectRequest(request),
    enabled: request.length > 0,
    retry: false,
  });

  const answer = async (allow: boolean) => {
    setIsAnswering(true);
    setAnswerError(null);
    try {
      // Leaving the app on purpose: the answer goes back to the assistant.
      window.location.assign(await answerConnectRequest(request, allow));
    } catch (error) {
      setAnswerError(describeError(error));
      setIsAnswering(false);
    }
  };

  if (request.length === 0) {
    return <ConnectMessage message={EXPIRED_MESSAGE} />;
  }
  if (described.isPending) {
    return <PageLoader message="Comprobando la petición…" />;
  }
  if (described.isError) {
    return <ConnectMessage message={describeError(described.error)} />;
  }

  const { clientName, redirectHost } = described.data;

  return (
    <section className="add-meal">
      <div className="container add-meal__content">
        <div className="add-meal__heading">
          <p className="eyebrow">Conectar con un asistente</p>
          <h1>{clientName} quiere usar tu diario</h1>
          <p>
            Podrá <strong>registrar</strong> comidas, entrenamientos y pasos, <strong>leer</strong>{" "}
            lo que llevas cada día y <strong>borrar</strong> lo que registre por error. Volverás a{" "}
            <strong>{redirectHost}</strong>.
          </p>
        </div>

        {answerError && (
          <p className="auth-form__error" role="alert">
            {answerError}
          </p>
        )}

        <div className="add-meal__actions">
          <button
            className="button button--primary"
            type="button"
            disabled={isAnswering}
            onClick={() => void answer(true)}
          >
            Permitir
          </button>
          <button
            className="button button--secondary"
            type="button"
            disabled={isAnswering}
            onClick={() => void answer(false)}
          >
            No permitir
          </button>
        </div>
      </div>
    </section>
  );
};

const ConnectMessage = ({ message }: { readonly message: string }) => (
  <div className="page-loader">
    <p className="auth-form__error" role="alert">
      {message}
    </p>
    <Link className="text-link" to="/dashboard">
      Ir al panel
    </Link>
  </div>
);
