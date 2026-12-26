import { apiRequest } from "./client";
import { PRODUCT_LIST_PATH } from "./products";

const sectionPath = /^\/[A-Za-z0-9_-]+(?:\/[A-Za-z0-9_-]+)*\/?$/;

type StorefrontDescription = {
  showProducts: boolean;
};

export async function getStorefrontDescription(signal: AbortSignal): Promise<StorefrontDescription> {
  const description = await apiRequest<unknown>("/api/storefront/description/", {
    acceptJson: true,
    cache: "no-store",
    credentials: "omit",
    expectedStatus: 200,
    signal,
  });

  if (!description || typeof description !== "object" || !("sections" in description)
    || !Array.isArray(description.sections)) {
    throw new Error("Invalid storefront description");
  }
  let showProducts = false;
  for (const section of description.sections) {
    if (!section || typeof section !== "object" || Array.isArray(section)
      || typeof section.type !== "string" || section.type.length === 0
      || typeof section.data_url !== "string" || sectionPath.exec(section.data_url)?.[0] !== section.data_url) {
      throw new Error("Invalid storefront section");
    }
    if (section.type === "product_commerce") {
      if (showProducts || section.data_url !== PRODUCT_LIST_PATH) {
        throw new Error("Invalid Product Commerce section");
      }
      showProducts = true;
    }
  }
  return { showProducts };
}
