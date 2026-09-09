"use client";

import { useParams } from "next/navigation";
import ChainReviewSheet from "@/components/calcChains/ChainReviewSheet";

export default function CalcChainReviewPage() {
  const { chainId } = useParams<{ chainId: string }>();
  return <ChainReviewSheet chainId={chainId} />;
}
