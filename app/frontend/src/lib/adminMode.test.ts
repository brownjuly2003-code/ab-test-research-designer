// @vitest-environment jsdom

import { afterEach, expect, it, vi } from "vitest";

import { isAdminMode } from "./adminMode";

const ADMIN_KEY = "ab-test:admin";

function denyStorage(): never {
  throw new DOMException("Storage blocked", "SecurityError");
}

afterEach(() => {
  vi.restoreAllMocks();
  window.localStorage.clear();
  window.sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

it("clears the session flag on exit while localStorage is blocked", () => {
  window.localStorage.setItem(ADMIN_KEY, "1");
  window.sessionStorage.setItem(ADMIN_KEY, "1");
  const blocked = vi.spyOn(window, "localStorage", "get").mockImplementation(denyStorage);

  window.history.replaceState(null, "", "/?admin=0");
  expect(isAdminMode()).toBe(false);
  expect.soft(window.sessionStorage.getItem(ADMIN_KEY)).toBeNull();

  blocked.mockRestore();
  window.history.replaceState(null, "", "/");
  expect(isAdminMode()).toBe(false);
  expect(window.localStorage.getItem(ADMIN_KEY)).toBeNull();
});

it("sets and reads the session flag while localStorage is blocked", () => {
  vi.spyOn(window, "localStorage", "get").mockImplementation(denyStorage);

  window.history.replaceState(null, "", "/?admin=1");
  expect(isAdminMode()).toBe(true);
  expect(window.sessionStorage.getItem(ADMIN_KEY)).toBe("1");

  window.history.replaceState(null, "", "/");
  expect(isAdminMode()).toBe(true);
});

it.each([
  { method: "getItem", url: "/" },
  { method: "setItem", url: "/?admin=1" }
] as const)("keeps operator mode off when sessionStorage $method fails", ({ method, url }) => {
  window.sessionStorage.setItem(ADMIN_KEY, "1");
  window.history.replaceState(null, "", url);
  vi.spyOn(Storage.prototype, method).mockImplementation(denyStorage);

  expect(isAdminMode()).toBe(false);
});
