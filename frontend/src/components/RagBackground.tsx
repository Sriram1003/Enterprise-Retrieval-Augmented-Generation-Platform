import React, { useEffect, useState } from 'react';
import ragVideo from '../../images/Retrieval-Augmented_Generation_p…_202608190046.mp4';

const RagBackground: React.FC = () => {
  const [mousePos, setMousePos] = useState({ x: 0, y: 0 });

  useEffect(() => {
    const handleMouseMove = (e: MouseEvent) => {
      // Extremely subtle parallax calculation
      const x = (e.clientX / window.innerWidth - 0.5) * 15;
      const y = (e.clientY / window.innerHeight - 0.5) * 15;
      setMousePos({ x, y });
    };

    // Only enable parallax if not reduced motion
    const prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    
    if (!prefersReducedMotion) {
      window.addEventListener('mousemove', handleMouseMove);
    }

    return () => window.removeEventListener('mousemove', handleMouseMove);
  }, []);

  return (
    <div className="fixed inset-0 pointer-events-none z-0 bg-black overflow-hidden" aria-hidden="true">
      {/* Ambient Light */}
      <div 
        className="absolute top-1/2 left-1/2 w-[800px] h-[800px] bg-white opacity-5 blur-[120px] rounded-full pointer-events-none z-0"
        style={{ transform: `translate(calc(-50% + ${mousePos.x * -0.5}px), calc(-50% + ${mousePos.y * -0.5}px))` }}
      ></div>
      
      {/* RAG Video Layer */}
      <div 
        className="absolute inset-0 z-0 transition-transform duration-1000 ease-out"
        style={{ transform: `translate(${mousePos.x}px, ${mousePos.y}px) scale(1.02)` }}
      >
        <video 
          className="w-full h-full object-cover opacity-30 mix-blend-screen"
          src={ragVideo} 
          autoPlay 
          loop 
          muted 
          playsInline
        />
      </div>

      {/* Subtle Readability Overlay (Layer 2) */}
      <div className="absolute inset-0 bg-black/70 z-10 backdrop-blur-[2px] sm:backdrop-blur-none"></div>
    </div>
  );
};

export default RagBackground;
