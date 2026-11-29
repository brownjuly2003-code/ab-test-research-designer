import { useCallback, useState } from "react";

import type { AnalysisResponsePayload, ResultsAnalysisResponse } from "../../lib/experiment";

type SectionResults = {
  observed: ResultsAnalysisResponse | null;
  ratio: ResultsAnalysisResponse | null;
  forExport: ResultsAnalysisResponse | null;
};

const emptyResults: SectionResults = { observed: null, ratio: null, forExport: null };

export function usePostHocResults(
  plan: AnalysisResponsePayload | null,
  projectId: string | null,
  historyRunId: string | undefined,
  isSavingProject: boolean
) {
  const [state, setState] = useState({ plan, projectId, historyRunId, revision: 0, ...emptyResults });
  if (state.plan !== plan || state.projectId !== projectId || state.historyRunId !== historyRunId) {
    const savingSameDraft = isSavingProject && state.projectId === null && projectId !== null
      && state.plan === plan && historyRunId === undefined && state.historyRunId === undefined;
    setState(savingSameDraft
      ? { ...state, projectId }
      : { plan, projectId, historyRunId, revision: state.revision + 1, ...emptyResults });
  }

  const setObservedResult = useCallback((observed: ResultsAnalysisResponse | null) => {
    setState(current => ({ ...current, observed, forExport: observed ?? current.ratio }));
  }, []);

  const { observed, ratio, forExport, revision } = state;
  function setRatioResult(ratio: ResultsAnalysisResponse | null) {
    // The previous form can finish after it unmounts, even after a round trip to the same project.
    setState(current => current.revision === revision
      ? { ...current, ratio, forExport: ratio ?? current.observed }
      : current);
  }

  return { observed, ratio, forExport, revision, setObservedResult, setRatioResult };
}
