"use client";

import { useEffect, useRef, useState } from "react";
import type { ShowcaseContent, ShowcaseExchange } from "@/content/demo-page";
import { isPlaceholder } from "@/content/demo-page";
import { EditableText } from "./PlaceholderBox";

// Scripted typing/reveal animation over the static content object passed in
// -- never calls the live /query endpoint (hard constraint #2). Generalised
// (this revision) to play through content.exchanges as a growing transcript:
// completed exchanges stay fully revealed above the one currently animating,
// so the section reads as an accumulating conversation, not a single card
// that gets replaced. Respects prefers-reduced-motion by skipping straight
// to every exchange's fully-revealed state with no animation at all.
//
// content.behaviour drives two real toggles, not just documentation:
//  - startOnScroll: when false, the sequence starts immediately on mount
//    instead of waiting for the section to scroll into view.
//  - loop: when true, the transcript clears and restarts from exchange 0
//    once the last exchange finishes instead of stopping.
//
// Design note: "idle" means specifically "not started yet, waiting on
// IntersectionObserver". There's deliberately no separate "started" boolean
// state -- the eslint-plugin-react-hooks set-state-in-effect rule flags
// setState called synchronously in an effect body as opposed to inside an
// external-system callback (network/observer/timer). Driving the
// IntersectionObserver -> "question" transition as a setState call inside
// the observer's own callback (not the effect body) satisfies that
// distinction for real, not just to silence the linter: the observer really
// is the external system this effect subscribes to.
// "idle" = not started yet (pre-IntersectionObserver-trigger) ONLY.
// "done" = the whole, non-looping transcript has finished -- kept distinct
// from "idle" so the IntersectionObserver-subscription effect (keyed off
// stage === "idle") never re-subscribes and restarts the sequence once it's
// already finished; the observer effect's dependency array includes `stage`,
// so reusing "idle" for both meanings would re-trigger it the moment stage
// returned to "idle" after the last exchange completed.
type Stage = "idle" | "question" | "typing" | "citations" | "calc" | "exchangeDone" | "done";

const TYPE_CHARS_PER_TICK = 2;
const TYPE_TICK_MS = 18;
// How long a fully-revealed exchange holds on screen, fully visible, before
// advancing to the next question. Trivially tunable in the 500-1000ms range.
const SEGMENT_HOLD_MS = 750;

export default function Showcase({ content }: { content: ShowcaseContent }) {
  const sectionRef = useRef<HTMLDivElement>(null);
  const [reducedMotion] = useState(
    () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
  const [stage, setStage] = useState<Stage>(content.behaviour.startOnScroll ? "idle" : "question");
  const [currentIndex, setCurrentIndex] = useState(0);
  const [typedLength, setTypedLength] = useState(0);

  // Once the sequence has started (stage moved off "idle") and reduced
  // motion is preferred, render every exchange fully revealed immediately --
  // this is a plain derived value, not state, so there's no effect+setState
  // round-trip for it at all.
  const effectiveIndex = reducedMotion && stage !== "idle" ? content.exchanges.length : currentIndex;
  const current: ShowcaseExchange | undefined = content.exchanges[effectiveIndex];

  // Subscribes to the IntersectionObserver (an external system) and calls
  // setStage from ITS callback, not synchronously in the effect body.
  useEffect(() => {
    if (stage !== "idle" || !content.behaviour.startOnScroll) return;
    const el = sectionRef.current;
    if (!el) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setStage("question");
          observer.disconnect();
        }
      },
      { threshold: 0.3 },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [stage, content.behaviour.startOnScroll]);

  // question -> typing (skipped under reduced motion -- effectiveIndex
  // already renders the fully-revealed state, so the stage machine doesn't
  // need to actually run in the background).
  useEffect(() => {
    if (stage !== "question" || reducedMotion) return;
    const t = setTimeout(() => setStage("typing"), 500);
    return () => clearTimeout(t);
  }, [stage, reducedMotion]);

  // Typewriter reveal of the current exchange's answer text. Skipped
  // entirely when the answer is itself an unfilled [[DEMO: ...]] marker --
  // a character-by-character SLICE of a placeholder string never matches
  // isPlaceholder()'s whole-string regex, so without this guard the raw
  // internal instruction text would animate onto the page letter by letter
  // instead of rendering as a boxed placeholder.
  useEffect(() => {
    if (stage !== "typing" || reducedMotion || !current) return;
    if (isPlaceholder(current.answer) || typedLength >= current.answer.length) {
      const t = setTimeout(() => setStage("citations"), 250);
      return () => clearTimeout(t);
    }
    const t = setTimeout(
      () => setTypedLength((n) => Math.min(n + TYPE_CHARS_PER_TICK, current.answer.length)),
      TYPE_TICK_MS,
    );
    return () => clearTimeout(t);
  }, [stage, reducedMotion, typedLength, current]);

  // citations -> calc (only if this exchange has one) -> exchangeDone.
  // exchangeDone is a dedicated terminal stage (not a reuse of "idle") so
  // the advance effect below never needs to guess whether a stage is the
  // pre-start state or a completed exchange -- a typedLength-based guess
  // broke on an exchange with a zero-length answer, where typedLength never
  // moves off 0.
  useEffect(() => {
    if (stage !== "citations" || reducedMotion || !current) return;
    const t = setTimeout(() => setStage(current.calc ? "calc" : "exchangeDone"), 500);
    return () => clearTimeout(t);
  }, [stage, reducedMotion, current]);

  useEffect(() => {
    if (stage !== "calc" || reducedMotion) return;
    const t = setTimeout(() => setStage("exchangeDone"), 500);
    return () => clearTimeout(t);
  }, [stage, reducedMotion]);

  // exchangeDone -> advance to the next exchange, or stop/loop once the
  // transcript is complete.
  useEffect(() => {
    if (stage !== "exchangeDone" || reducedMotion) return;
    const t = setTimeout(() => {
      setTypedLength(0);
      const next = currentIndex + 1;
      if (next >= content.exchanges.length) {
        if (content.behaviour.loop) {
          setCurrentIndex(0);
          setStage("question");
        } else {
          // Stop. Advance currentIndex PAST the end (same convention
          // effectiveIndex uses for reduced motion) rather than reverting
          // stage to "idle" -- the "current exchange" render branch's
          // showAnswer/showCitations/showCalc flags are keyed off stage, so
          // reverting to "idle" while still pointing at the last exchange
          // would make it flicker back to hidden right after finishing.
          // Pushing the index past the end instead makes the last exchange
          // render via the unconditional "completed exchanges" list below,
          // which is always fully revealed.
          setCurrentIndex(content.exchanges.length);
          setStage("done");
        }
      } else {
        setCurrentIndex(next);
        setStage("question");
      }
    }, SEGMENT_HOLD_MS);
    return () => clearTimeout(t);
  }, [stage, reducedMotion, currentIndex, content.exchanges.length, content.behaviour.loop]);

  // Manual play/refresh control -- the fallback trigger if
  // IntersectionObserver isn't viable, and the only way to replay once the
  // sequence has already run. From idle, starts the sequence; from any other
  // stage, resets the transcript back to exchange 0 and restarts.
  function handlePlayOrReplay() {
    if (stage === "idle") {
      setStage("question");
      return;
    }
    setCurrentIndex(0);
    setTypedLength(0);
    setStage("question");
  }

  // Once an exchange's answer/citations/calc have been revealed, they must
  // stay revealed through the "exchangeDone" hold -- previously these flags
  // dropped back to false the instant typing/citations/calc finished
  // (before the SEGMENT_HOLD_MS pause), fading the whole answer out to
  // invisible and back in a moment later. That opacity round-trip was the
  // reported "flash to white". "exchangeDone" is included in all three below
  // so the fully-revealed state simply holds, unchanged, for the pause.
  const showAnswer = stage === "typing" || stage === "citations" || stage === "calc" || stage === "exchangeDone";
  const showCitationsNow = stage === "citations" || stage === "calc" || stage === "exchangeDone";
  const showCalcNow = stage === "calc" || stage === "exchangeDone";

  return (
    <section id="showcase" ref={sectionRef} className="mx-auto max-w-3xl px-6 pt-24 pb-12 bg-cream">
      <EditableText
        as="h2"
        value={content.heading}
        className="font-display font-semibold text-3xl text-pine-950 mb-3 text-center"
      />
      <EditableText as="p" value={content.subhead} className="text-base text-muted mb-6 text-center" />

      <div className="flex justify-center mb-6">
        <button
          type="button"
          onClick={handlePlayOrReplay}
          className="flex items-center gap-1.5 text-sm text-pine-700 hover:text-pine-900 border border-border rounded-full px-3 py-1.5 transition-colors"
        >
          <span aria-hidden="true">{stage === "idle" ? "▶" : "↻"}</span>
          {stage === "idle" ? "Play demo" : "Replay"}
        </button>
      </div>

      <div className="border border-border rounded-xl p-6 flex flex-col gap-6 bg-bone shadow-sm">
        {content.exchanges.slice(0, effectiveIndex).map((exchange, i) => (
          <ExchangeCard key={i} exchange={exchange} answerText={exchange.answer} showCitations showCalc />
        ))}
        {current && effectiveIndex < content.exchanges.length && (
          <ExchangeCard
            key={effectiveIndex}
            exchange={current}
            answerText={stage === "typing" ? current.answer.slice(0, typedLength) : current.answer}
            showQuestion={stage !== "idle"}
            showAnswer={showAnswer}
            showCitations={showCitationsNow}
            showCalc={showCalcNow}
            typing={stage === "typing"}
          />
        )}
      </div>
    </section>
  );
}

function ExchangeCard({
  exchange,
  answerText,
  showQuestion = true,
  showAnswer = true,
  showCitations = true,
  showCalc = true,
  typing = false,
}: {
  exchange: ShowcaseExchange;
  answerText: string;
  showQuestion?: boolean;
  showAnswer?: boolean;
  showCitations?: boolean;
  showCalc?: boolean;
  typing?: boolean;
}) {
  return (
    <div className="flex flex-col gap-5">
      <div
        className={`self-end max-w-[85%] bg-pine-900 text-cream rounded-lg px-4 py-2.5 transition-opacity duration-500 ${
          showQuestion ? "opacity-100" : "opacity-0"
        }`}
      >
        <EditableText as="p" value={exchange.user} />
      </div>

      <div
        className={`max-w-[90%] bg-cream border border-border rounded-lg px-4 py-3 transition-opacity duration-500 ${
          showAnswer ? "opacity-100" : "opacity-0"
        }`}
      >
        <p className="leading-relaxed">
          <EditableText value={answerText} />
          {typing && (
            <span aria-hidden="true" className="inline-block w-[2px] h-4 bg-pine-800 ml-0.5 animate-pulse align-middle" />
          )}
        </p>
        {exchange.citations && exchange.citations.length > 0 && (
          <div
            className={`flex flex-wrap gap-2 mt-3 transition-opacity duration-500 ${
              showCitations ? "opacity-100" : "opacity-0"
            }`}
          >
            {exchange.citations.map((c, i) => (
              <span key={i} className="clause-ref">
                [{c.clauseRef}]
              </span>
            ))}
          </div>
        )}
      </div>

      {exchange.calc && (
        <div
          className={`border-t border-border pt-5 transition-all duration-500 ${
            showCalc ? "opacity-100 translate-y-0" : "opacity-0 translate-y-2"
          }`}
        >
          <p className="font-display font-semibold text-lg text-pine-900 mb-3">{exchange.calc.title}</p>
          <dl className="grid grid-cols-1 sm:grid-cols-2 gap-y-1.5 text-sm">
            {exchange.calc.inputs.map((input, i) => (
              <div key={i} className="contents">
                <dt className="text-muted">{input.label}</dt>
                <dd className="text-left sm:text-right font-mono">{input.value}</dd>
              </div>
            ))}
          </dl>
          <dl className="grid grid-cols-1 sm:grid-cols-2 gap-y-1.5 text-sm mt-2 border-t border-border pt-2">
            {exchange.calc.results.map((result, i) => (
              <div key={i} className="contents">
                <dt className="text-muted font-medium">{result.label}</dt>
                <dd className="text-left sm:text-right font-mono font-semibold text-pine-900">{result.value}</dd>
              </div>
            ))}
          </dl>
          <span className="clause-ref inline-block mt-3">[{exchange.calc.clauseRef}]</span>
        </div>
      )}
    </div>
  );
}
