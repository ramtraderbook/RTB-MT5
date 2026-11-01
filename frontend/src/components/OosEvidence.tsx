import type { OosOutcome, OosSampleAdvisory } from "../api/types";

export function outcomeLabel(value: string, outcome?: OosOutcome | null): string {
  if (outcome?.positive_inconclusive || value === "positive_inconclusive" || value === "CANDIDATE_POSITIVE_INCONCLUSIVE" || value === "POSITIVE_INCONCLUSIVE") return "Positivo no concluyente";
  if (value === "approved") return "Approved for demo";
  if (value === "rejected") return "Rejected";
  return value.replaceAll("_", " ");
}

const show = (value: number | string | null | undefined) => value ?? "no disponible";

export function OosEvidence({ outcome, advisory, positive = false }: { outcome?: OosOutcome | null; advisory?: OosSampleAdvisory | null; positive?: boolean }) {
  if (!outcome && !advisory && !positive) return null;
  return <div className="oos-evidence">
    {(outcome?.positive_inconclusive || positive) && <>
      <p>{outcome?.reason_es ?? "no disponible"}</p>
      <p>Beneficio neto: {show(outcome?.net_profit)} · Operaciones: {show(outcome?.trade_count)} · Ganadoras: {show(outcome?.win_count)}</p>
      <p>Acierto observado: {show(outcome?.observed_hit_rate_percent)}% · Equilibrio: {show(outcome?.breakeven_hit_rate_percent)}% · Intervalo 95%: {show(outcome?.confidence_low_percent)} – {show(outcome?.confidence_high_percent)}%</p>
      <p>Operaciones estimadas necesarias: {show(outcome?.trades_needed_estimate)}</p>
    </>}
    {(advisory || positive || outcome?.positive_inconclusive) && <><p>Operaciones OOS esperadas {show(advisory?.expected_oos_trades)} · necesarias {show(advisory?.trades_needed)}</p><p>Estado: {show(advisory?.status)} · {show(advisory?.caveat)}</p></>}
  </div>;
}
