/** biome-ignore-all lint/style/useNamingConvention: Environment variables use uppercase naming convention */
import { describe, expect, it } from 'bun:test';

describe('instrumentation', () => {
  it('does not import the metrics server or start collectors when disabled', async () => {
    const script = `
      import { mock } from 'bun:test';
      mock.module('@/lib/metrics-server', () => { throw new Error('metrics server imported'); });
      const { register } = await import('./src/instrumentation');
      await register();
    `;
    const child = Bun.spawn(['bun', '-e', script], {
      env: { ...process.env, NEXT_RUNTIME: 'nodejs', METRICS_ENABLED: 'false' },
      stdout: 'pipe',
      stderr: 'pipe',
    });
    const [code, stderr] = await Promise.all([child.exited, new Response(child.stderr).text()]);
    expect(stderr).toBe('');
    expect(code).toBe(0);
  });
});
