'use client';

import { FeedbackShowcase } from '@/components/molecules/feedback-showcase';
import { FormsShowcase } from '@/components/molecules/forms-showcase';
import { NavigationShowcase } from '@/components/molecules/navigation-showcase';
import { OverlaysShowcase } from '@/components/molecules/overlays-showcase';

export default function InteractiveShowcases({ initialDate }: { initialDate: string }) {
  return (
    <>
      <NavigationShowcase />
      <FormsShowcase />
      <OverlaysShowcase />
      <FeedbackShowcase initialDate={initialDate} />
    </>
  );
}
