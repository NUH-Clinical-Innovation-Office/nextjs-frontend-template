'use client';

import dynamic from 'next/dynamic';
import { useEffect, useRef, useState } from 'react';

const placeholder = <div className="min-h-32" />;
const Showcases = dynamic(() => import('@/components/molecules/interactive-showcases'), {
  loading: () => placeholder,
});

export function DeferredShowcases({ initialDate }: { initialDate: string }) {
  const ref = useRef<HTMLElement>(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry?.isIntersecting) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { rootMargin: '600px' },
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return (
    <section ref={ref} aria-label="Interactive showcases" className="flex flex-col gap-12">
      {visible ? <Showcases initialDate={initialDate} /> : placeholder}
    </section>
  );
}
