export type ManagementArea = "contacts" | "invoicing" | "organization" | "capabilities";

export type OperatorOrganization = {
  id: number;
  name: string;
  status: "active";
  role: "owner" | "administrator" | "manager" | "staff";
  permissions: string[];
  areas: ManagementArea[];
  website_settings_available?: boolean;
};

export type OperatorAccessContext = {
  organizations: OperatorOrganization[];
};
