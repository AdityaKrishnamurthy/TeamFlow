import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";

const loginSchema = z.object({
  email: z.string().email("Enter a valid email address."),
  password: z.string().min(1, "Password is required."),
});

const registerSchema = z.object({
  name: z.string().trim().min(1, "Name is required.").max(120, "Name is too long."),
  email: z.string().email("Enter a valid email address."),
  password: z.string().min(10, "Password must be at least 10 characters.").max(128, "Password is too long."),
});

export type LoginFormValues = z.infer<typeof loginSchema>;
export const loginResolver = zodResolver(loginSchema);

export type RegisterFormValues = z.infer<typeof registerSchema>;
export const registerResolver = zodResolver(registerSchema);

