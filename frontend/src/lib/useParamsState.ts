import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";

/** حالة الفلاتر في عنوان الصفحة: قابلة للمشاركة والرجوع. تغيير أي فلتر يعيد الصفحة إلى 1. */
export function useParamsState<K extends string>(keys: readonly K[]) {
  const [sp, setSp] = useSearchParams();
  const values = useMemo(() => {
    const o = {} as Record<K | "page", string>;
    for (const k of [...keys, "page"] as (K | "page")[]) o[k] = sp.get(k) ?? "";
    return o;
  }, [sp, keys]);
  const set = useCallback(
    (patch: Partial<Record<K | "page", string>>) => {
      setSp((prev) => {
        const n = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(patch) as [string, string | undefined][]) {
          if (v) n.set(k, v);
          else n.delete(k);
        }
        if (!("page" in patch)) n.delete("page");
        return n;
      }, { replace: true });
    },
    [setSp],
  );
  const page = Math.max(1, Number(values.page) || 1);
  return { values, set, page };
}
