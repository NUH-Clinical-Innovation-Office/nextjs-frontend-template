import { BasicComponentsShowcase } from '@/components/molecules/basic-components-showcase';
import { ColorPaletteShowcase } from '@/components/molecules/color-palette-showcase';
import { DeferredShowcases } from '@/components/molecules/deferred-showcases';
import { Footer } from '@/components/molecules/footer';
import { Header } from '@/components/molecules/header';
import { HeroShowcase } from '@/components/molecules/hero-showcase';
import { TooltipProvider } from '@/components/ui/tooltip';

export default function Home() {
  return (
    <TooltipProvider>
      <div className="font-sans min-h-screen bg-background text-foreground">
        <Header />
        <main className="max-w-4xl mx-auto px-8 py-12 flex flex-col gap-12">
          <HeroShowcase />
          <ColorPaletteShowcase />
          <BasicComponentsShowcase />
          <DeferredShowcases initialDate={new Date().toISOString()} />
        </main>
        <Footer />
      </div>
    </TooltipProvider>
  );
}
