import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  deleteDayEvent,
  getDayEvents,
  getDayWater,
  getWeighIns,
} from "../../api/dayExtrasApi";

export const dayExtraKeys = {
  events: (day: string) => ["events", day] as const,
  water: (day: string) => ["water", day] as const,
  weighIns: ["weights", "entries"] as const,
};

export const useDayEvents = (day: string) =>
  useQuery({ queryKey: dayExtraKeys.events(day), queryFn: () => getDayEvents(day) });

export const useDeleteDayEvent = (day: string) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: deleteDayEvent,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: dayExtraKeys.events(day) });
    },
  });
};

export const useDayWater = (day: string) =>
  useQuery({ queryKey: dayExtraKeys.water(day), queryFn: () => getDayWater(day) });

export const useWeighIns = () =>
  useQuery({ queryKey: dayExtraKeys.weighIns, queryFn: getWeighIns });
