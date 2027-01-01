import { ApiError, apiRequest } from "./client";
import { PRODUCT_LIST_PATH } from "./products";

const sectionPath = /^\/[A-Za-z0-9_-]+(?:\/[A-Za-z0-9_-]+)*\/?$/;

export type WebsiteHeader = { website_title: string; website_description: string };

export const defaultWebsiteHeader: WebsiteHeader = {
  website_title: "Commerce Architect",
  website_description: "Authentication and catalog development surface",
};

type InstallationDescription =
  | { setupPending: true; uninitialized: boolean }
  | { setupPending: false; showProducts: boolean; header: WebsiteHeader };

export async function getInstallationDescription(signal: AbortSignal): Promise<InstallationDescription> {
  let description: unknown;
  try {
    description = await apiRequest<unknown>("/api/installation/description/", {
      acceptJson: true,
      cache: "no-store",
      credentials: "omit",
      expectedStatus: 200,
      signal,
    });
  } catch (error) {
    if (error instanceof ApiError && error.status === 503 && error.body.code === "installation_uninitialized") {
      return { setupPending: true, uninitialized: true };
    }
    throw error;
  }

  if (!description || typeof description !== "object" || !("sections" in description)
    || !Array.isArray(description.sections)) {
    throw new Error("Invalid installation description");
  }
  if ("setup_pending" in description) {
    if (description.setup_pending !== true || description.sections.length !== 0) {
      throw new Error("Invalid pending installation description");
    }
    return { setupPending: true, uninitialized: false };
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
  const header = {
    website_title: "website_title" in description && typeof description.website_title === "string"
      ? description.website_title : defaultWebsiteHeader.website_title,
    website_description: "website_description" in description && typeof description.website_description === "string"
      ? description.website_description : defaultWebsiteHeader.website_description,
  };
  return { setupPending: false, showProducts, header };
}


export async function getPublicCustomerIdentity(signal: AbortSignal): Promise<boolean> {
  const result = await apiRequest<unknown>("/api/installation/customer-identity/", {
    acceptJson: true,
    cache: "no-store",
    credentials: "omit",
    expectedStatus: 200,
    signal,
  });
  return Boolean(result && typeof result === "object" && "is_enabled" in result && result.is_enabled === true);
}
