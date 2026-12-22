import { t } from "../i18n";
import { validationMessages } from "../lib/validation";

const validationIssueKeys = new Map(
  Object.entries(validationMessages).map(([key, message]) => [message, key])
);

export function translateValidationIssue(issue: string): string {
  const key = validationIssueKeys.get(issue);
  return key ? t(`wizardDraft.validation.${key}`, { defaultValue: issue }) : issue;
}
