import "./globals.css";

export const metadata = { title: "Hedonfit Dashboard" };

export default function Layout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
