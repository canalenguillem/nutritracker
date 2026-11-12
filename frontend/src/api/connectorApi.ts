import { z } from "zod";

import { httpClient } from "./httpClient";

const connectRequestSchema = z.object({
  client_name: z.string(),
  redirect_host: z.string(),
});

const connectAnswerSchema = z.object({
  redirect_url: z.string().url(),
});

export interface ConnectRequest {
  readonly clientName: string;
  readonly redirectHost: string;
}

export const fetchConnectRequest = async (request: string): Promise<ConnectRequest> => {
  const response = await httpClient.get<unknown>("/connector/request", {
    params: { req: request },
  });
  const parsed = connectRequestSchema.parse(response.data);
  return { clientName: parsed.client_name, redirectHost: parsed.redirect_host };
};

/** Where to send the browser back to: the assistant, with its answer. */
export const answerConnectRequest = async (request: string, allow: boolean): Promise<string> => {
  const response = await httpClient.post<unknown>("/connector/answer", { request, allow });
  return connectAnswerSchema.parse(response.data).redirect_url;
};
