import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  deleteAiKey,
  getAiSettings,
  saveAiKey,
  updateAiSettings,
} from "../../api/aiSettingsApi";
import type { AiSettings } from "../../types/ai";

export const aiSettingsKey = ["ai-settings"] as const;

export const useAiSettings = () =>
  useQuery({ queryKey: aiSettingsKey, queryFn: getAiSettings });

/** Every change answers with the settings as they now stand, so no refetch is needed. */
const useAiChange = <Input,>(change: (input: Input) => Promise<AiSettings>) => {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: change,
    onSuccess: async (settings) => {
      queryClient.setQueryData(aiSettingsKey, settings);
      // Whether the estimator and the week summary are on depends on this.
      await queryClient.invalidateQueries({ queryKey: ["weeks"] });
    },
  });
};

export const useSaveAiKey = () => useAiChange(saveAiKey);
export const useDeleteAiKey = () => useAiChange(deleteAiKey);
export const useUpdateAiSettings = () => useAiChange(updateAiSettings);
