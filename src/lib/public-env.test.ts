import { expect, it } from 'bun:test';
import { publicEnv } from '@/lib/public-env';

it('exposes public configuration with a fallback', () => {
  expect(publicEnv.NEXT_PUBLIC_API_URL).toBe(
    process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:3000/api',
  );
});
