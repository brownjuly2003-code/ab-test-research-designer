import { useTranslation } from "react-i18next";

import Skeleton from "../Skeleton";

export default function ChartLoading({ height }: { height?: string }) {
  const { t } = useTranslation();
  return (
    <>
      <p className="muted" role="status">{t("results.powerCurve.loadingChart")}</p>
      {height && <Skeleton height={height} />}
    </>
  );
}
