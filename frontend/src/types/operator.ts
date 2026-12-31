export type ManagementArea = "contacts" | "invoicing" | "organization" | "capabilities";

export type OperatorOrganization = {
  id: number;
  name: string;
  status: "active";
  role: "owner" | "administrator" | "manager" | "staff";
  permissions: string[];
  areas: ManagementArea[];
};

export type OperatorAccessContext = {
  organizations: OperatorOrganization[];
};
