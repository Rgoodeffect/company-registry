import { api } from "../api/client";
import type { Category, DocumentType } from "../api/types";
import { useApi } from "./useApi";

export const useCategories = (includeInactive = false) =>
  useApi(() => api<Category[]>("/categories", { query: { include_inactive: includeInactive || undefined } }), [includeInactive]);

export const useDocumentTypes = () => useApi(() => api<DocumentType[]>("/document-types"), []);
