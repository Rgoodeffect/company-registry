import { api } from "../api/client";
import type { Duplicate } from "../api/types";
import { DuplicateList } from "../components/DuplicateList";
import { ErrorBox, Field, Loading, PageHeader } from "../components/ui";
import { DUP_STATUS } from "../lib/labels";
import { useApi } from "../lib/useApi";
import { useParamsState } from "../lib/useParamsState";

const KEYS = ["status"] as const;

export function DuplicatesPage() {
  const { values, set } = useParamsState(KEYS);
  const status = values.status || "open";
  const { data, error, loading, reload } = useApi(() => api<Duplicate[]>("/duplicates", { query: { status, limit: 500 } }), [status]);
  return (
    <>
      <PageHeader title="اشتباهات التكرار" sub="تُكتشف تلقائياً عند الإضافة والتعديل (الاسم بعد التطبيع، الهاتف، السجل التجاري، الرقم الضريبي). لا دمج تلقائي." />
      <div className="card">
        <div className="filters">
          <Field label="الحالة">
            <select value={status} onChange={(e) => set({ status: e.target.value === "open" ? "" : e.target.value })}>
              {Object.entries(DUP_STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              <option value="all">الكل</option>
            </select>
          </Field>
        </div>
        <ErrorBox error={error} onRetry={reload} />
        {loading && !data ? <Loading /> : data && <DuplicateList items={data} reload={reload} />}
      </div>
    </>
  );
}
