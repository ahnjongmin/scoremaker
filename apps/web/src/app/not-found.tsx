import Link from "next/link";

export default function NotFound() {
  return (
    <div className="grid min-h-screen place-items-center px-4 text-center">
      <div>
        <p className="font-mono text-sm text-accent-400">404</p>
        <h1 className="mt-2 text-2xl font-semibold">페이지를 찾을 수 없습니다</h1>
        <Link href="/" className="mt-6 inline-block text-sm text-accent-400 hover:underline">홈으로</Link>
      </div>
    </div>
  );
}
