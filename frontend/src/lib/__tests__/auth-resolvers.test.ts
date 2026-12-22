import { describe, expect, it } from "vitest";

import { loginResolver, registerResolver } from "../auth-resolvers";

const options = { fields: {}, shouldUseNativeValidation: false };

describe("auth form validation", () => {
  it("rejects invalid sign-in fields", async () => {
    const result = await loginResolver({ email: "invalid", password: "" }, undefined, options);
    expect(result.errors.email).toBeDefined();
    expect(result.errors.password).toBeDefined();
  });

  it("enforces the registration password boundaries", async () => {
    for (const length of [9, 129]) {
      const result = await registerResolver(
        { name: "Example", email: "example@example.com", password: "a".repeat(length) },
        undefined,
        options,
      );
      expect(result.errors.password).toBeDefined();
    }
  });

  it("accepts valid registration and trims the name", async () => {
    const result = await registerResolver(
      { name: "  Example  ", email: "example@example.com", password: "1234567890" },
      undefined,
      options,
    );
    expect(result.errors).toEqual({});
    expect(result.values.name).toBe("Example");
  });
});
