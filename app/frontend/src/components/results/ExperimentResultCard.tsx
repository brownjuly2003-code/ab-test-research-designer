import type { ReactNode } from "react";

import { t } from "../../i18n";
import Icon from "../Icon";
import type { useExperimentResult } from "./useExperimentResult";

type Props = {
  section: "decision" | "liveStats";
  experimentId: string | null;
  state: ReturnType<typeof useExperimentResult>;
  beforeRefresh?: () => void;
  children: ReactNode;
};

export default function ExperimentResultCard({ section, experimentId, state, beforeRefresh, children }: Props) {
  const { loading, error, wait, refresh, disabled } = state;
  return (
    <div className="card" style={{ overflowWrap: "anywhere" }}>
      <h3>{t(`results.${section}.title`)}</h3>
      <p className="muted">{t(`results.${section}.description`)}</p>
      {experimentId ? (
        <div className="actions" style={{ marginTop: "var(--space-4)" }}>
          <button className="btn secondary" type="button" disabled={disabled} onClick={() => {
            beforeRefresh?.();
            void refresh();
          }}>
            {t(`results.${section}.${loading ? "refreshing" : "refresh"}`)}
          </button>
          {wait ? <p className="status" role="status">{wait}</p> : null}
        </div>
      ) : (
        <div className="callout" style={{ marginTop: "var(--space-4)" }}>
          <Icon name="info" className="icon icon-inline" />
          <span>{t(`results.${section}.saveFirst`)}</span>
        </div>
      )}
      {error ? <div className="error">{error}</div> : null}
      {children}
    </div>
  );
}
