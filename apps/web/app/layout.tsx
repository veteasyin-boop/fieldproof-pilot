import "@fontsource-variable/manrope";
import "./style.css";
export const metadata = {
  title: "Fieldproof · Meeting verification",
  manifest: "/manifest.json",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
