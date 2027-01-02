# Contacts

## 1. Purpose

Provide authorized operators with a simple, searchable contact list within the Management workspace, modeled on the familiar iPhone Contacts experience.

## 2. Management workspace

Contacts is core Management functionality. Default to Contacts when an authorized operator enters Management.

- After CT-01, show **Contacts**, **Capabilities**, **Organization** in that order, subject to access.
- After INV-01, show **Contacts**, **Invoicing**, **Capabilities**, **Organization** in that order, subject to access. Introduce the Invoicing tab with its functionality.

## 3. Contact information

A contact may represent an individual or a business.

The initial fields are:

- First and last name
- Company or business name
- Phone numbers
- Email addresses
- Postal addresses
- Preferred contact method (text, email, voice, or unspecified)
- Notes

Support multiple phone numbers, email addresses and postal addresses with familiar labels such as home, work and mobile, where applicable. Require sufficient information to identify the contact; other information is optional.

## 4. Operator experience

- Display a searchable, alphabetically ordered list of contacts.
- Search by individual name, business name, phone number or email address.
- Add a contact.
- Select a contact to view its details.
- Edit existing contact information.
- Delete a contact after confirming the action.

Owner, Administrator, Manager and Staff can view, create and edit contacts within their Organization. Owner, Administrator and Manager can also delete contacts. Record deletions in the existing audit history without contact details. Contact information is internal to Management. A contact can exist independently of a platform user account.

## 5. Invoicing integration

Implement Contacts before Invoicing. Operators can select an existing contact to populate the invoice's billing information or enter it directly on the invoice form. Offer to save manually entered billing information to Contacts.

Invoices retain their own billing information. Deleting a contact leaves invoices and other commercial records intact. [Contacts implementation requirements](CT-01.md) · [Invoicing design](../invoicing/INVOICING.md)
