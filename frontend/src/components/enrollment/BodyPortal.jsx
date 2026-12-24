import { createPortal } from 'react-dom';

// Renders enrollment pop-ups straight into <body>. A parent with a transform, filter or kept animation (for
// example .animate-fadeIn, which ends with `forwards` and keeps transform: translateY(0)) becomes the containing
// block for `position: fixed`, so an overlay rendered inside it would cover only that parent, not the screen.
// React events still bubble through the component tree as before; only the DOM position changes.
const BodyPortal = ({ children }) => createPortal(children, document.body);

export default BodyPortal;
