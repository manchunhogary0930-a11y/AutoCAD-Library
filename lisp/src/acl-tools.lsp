;;; ---------------------------------------------------------------
;;; acl-tools.lsp - commands of the AutoCAD Library (ACL)
;;;
;;; This is the hand-written part. scripts/build_library.py puts the
;;; block geometry in front of it and writes lisp/acl-library.lsp,
;;; which is the file to load in AutoCAD.
;;;
;;; Commands
;;;   SECMARK    section marker: circle + cut line + tail, any angle
;;;   TCHAIRS    table set: chairs follow the table size
;;;   TCSIZE     resize a table set; chairs are re-counted
;;;   NARROW     north arrow, 9 styles, any direction
;;;   NSTYLE     change the style of placed north arrows
;;;   ACLSCALE   drawing scale for annotation symbols (default 1:100)
;;;   ACLBLOCKS  define every library block in this drawing
;;;   ACLHELP    list the commands
;;;
;;; Units: millimetres. Points are taken in the current UCS and placed
;;; in WCS; rotations assume the World UCS.
;;; ---------------------------------------------------------------

(vl-load-com)

;; Defaults, kept for the session
(if (not acl:*scale*) (setq acl:*scale* 100.0))
(if (not acl:*secno*) (setq acl:*secno* "1"))
(if (not acl:*sheet*) (setq acl:*sheet* "S701"))
(if (not acl:*tlen*) (setq acl:*tlen* 1600.0))
(if (not acl:*twid*) (setq acl:*twid* 800.0))
(if (not acl:*nstyle*) (setq acl:*nstyle* 1))

;;; ---------------------------------------------------------------
;;; Helpers
;;; ---------------------------------------------------------------
(defun acl:doc () (vla-get-ActiveDocument (vlax-get-acad-object)))

(defun acl:space ()
  (if (= 1 (getvar "CVPORT"))
    (vla-get-PaperSpace (acl:doc))
    (vla-get-ModelSpace (acl:doc))
  )
)

(defun acl:begin () (vla-StartUndoMark (acl:doc)) (setq acl:*undo* T))

(defun acl:end ()
  (if acl:*undo*
    (progn (vla-EndUndoMark (acl:doc)) (setq acl:*undo* nil))
  )
)

(defun acl:error (msg)
  (acl:end)
  (if (not (wcmatch (strcase msg) "*BREAK*,*CANCEL*,*EXIT*,*QUIT*"))
    (princ (strcat "\nACL error: " msg))
  )
  (princ)
)

(defun acl:round (x) (fix (+ x 0.5)))

;; Make a layer if it is missing. Colours come from acl:*layers*.
(defun acl:layer (name / c)
  (if (not (tblsearch "LAYER" name))
    (progn
      (setq c (cdr (assoc name acl:*layers*)))
      (entmake
        (list '(0 . "LAYER")
              '(100 . "AcDbSymbolTableRecord")
              '(100 . "AcDbLayerTableRecord")
              (cons 2 name)
              '(70 . 0)
              (cons 62 (if c c 7))
              '(6 . "Continuous")
        )
      )
    )
  )
  name
)

;; Define a library block from acl:*blockdata* if the drawing lacks it.
(defun acl:ensure-block (name / rec)
  (cond
    ((tblsearch "BLOCK" name) T)
    ((setq rec (assoc name acl:*blockdata*))
     ;; nested blocks must exist before this one is opened
     (foreach e (cdddr rec)
       (if (= (cdr (assoc 0 e)) "INSERT")
         (acl:ensure-block (cdr (assoc 2 e)))
       )
     )
     (entmake (list '(0 . "BLOCK") (cons 2 name) (cons 70 (cadr rec))
                    '(10 0.0 0.0 0.0) '(8 . "0")))
     (foreach e (cdddr rec) (entmake e))
     (if (entmake '((0 . "ENDBLK") (8 . "0")))
       T
       (progn (princ (strcat "\nACL: could not define block " name ".")) nil)
     )
    )
    (T (princ (strcat "\nACL: unknown block " name ".")) nil)
  )
)

;; Insert a block at a WCS point. rot in radians, scl uniform scale.
(defun acl:insert (name ptw rot scl layer / obj)
  (if (acl:ensure-block name)
    (progn
      (setq obj (vla-InsertBlock (acl:space) (vlax-3d-point ptw) name scl scl scl rot))
      (if layer (vla-put-Layer obj (acl:layer layer)))
      obj
    )
  )
)

;; Text angle for a symbol rotated by a (radians): turn it by 180 degrees
;; when it would read upside down. Same rule as readable_angle() in
;; scripts/acl_geometry.py.
(defun acl:readable (a / e)
  (setq e 1e-8
        a (rem a (* 2.0 pi))
  )
  (if (< a 0.0) (setq a (+ a (* 2.0 pi))))
  (if (and (> a (+ (* 0.5 pi) e)) (<= a (+ (* 1.5 pi) e))) (+ a pi) a)
)

;; Put an attribute at distance dy from point c, square to the text
;; direction ta, reading along ta.
(defun acl:place-att (att c dy ta)
  (vla-put-Rotation att ta)
  (vla-put-TextAlignmentPoint att (vlax-3d-point (polar c (+ ta (* 0.5 pi)) dy)))
)

;;; ---------------------------------------------------------------
;;; Section marker
;;; ---------------------------------------------------------------
(defun c:SECMARK (/ *error* no sheet p1 p2 side sfx a ta d s head tag)
  (setq *error* acl:error)
  (setq no (getstring (strcat "\nSection number <" acl:*secno* ">: ")))
  (if (/= no "") (setq acl:*secno* no))
  (setq sheet (getstring (strcat "\nSheet number <" acl:*sheet* ">: ")))
  (if (/= sheet "") (setq acl:*sheet* sheet))
  (setq s acl:*scale*)
  (if (and (setq p1 (getpoint "\nCentre of the section marker circle: "))
           (setq p2 (getpoint p1 "\nEnd of the cut line: ")))
    (progn
      (initget "Left Right")
      (setq side (getkword "\nLooking to the [Left/Right] of the cut line <Left>: "))
      (setq sfx (if (= side "Right") "D" "U")
            p1  (trans p1 1 0)
            p2  (trans p2 1 0)
            a   (angle p1 p2)
            d   (distance p1 p2)
      )
      (if (< d (* (+ acl:*sec-tri* acl:*sec-tail-w*) s))
        (princ "\nThe cut line is too short at this scale. Pick a point further away, or check ACLSCALE.")
        (progn
          (acl:begin)
          (setq head (acl:insert (strcat "ACL_SECMARK_HEAD_" sfx) p1 a s "A-ANNO-SYMB"))
          (setq ta (acl:readable a))
          (foreach att (vlax-invoke head 'GetAttributes)
            (setq tag (strcase (vla-get-TagString att)))
            (cond
              ((= tag "SECNO")
               (vla-put-TextString att acl:*secno*)
               (acl:place-att att p1 (* acl:*sec-num-y* s) ta))
              ((= tag "SHEET")
               (vla-put-TextString att acl:*sheet*)
               (acl:place-att att p1 (- (* acl:*sec-num-y* s)) ta))
            )
          )
          (entmake
            (list '(0 . "LINE")
                  (cons 8 (acl:layer "A-ANNO-SYMB"))
                  (cons 10 (polar p1 a (* acl:*sec-tri* s)))
                  (cons 11 (polar p2 (+ a pi) (* acl:*sec-tail-w* s)))
            )
          )
          (acl:insert (strcat "ACL_SECMARK_TAIL_" sfx) p2 a s "A-ANNO-SYMB")
          (acl:end)
        )
      )
    )
  )
  (princ)
)

;;; ---------------------------------------------------------------
;;; Table and chair sets
;;; ---------------------------------------------------------------
;; Chair base points and rotations around a table centred on 0,0.
;; Same rule as seat_positions() in scripts/acl_geometry.py:
;; long sides get fix(L / pitch) chairs, ends get fix(W / pitch),
;; at least one on every side.
(defun acl:seat-positions (len wid / ns ne i x y out)
  (setq ns (max 1 (fix (/ len acl:*chair-pitch*)))
        ne (max 1 (fix (/ wid acl:*chair-pitch*)))
        i  0
  )
  (while (< i ns)
    (setq x (+ (/ len -2.0) (* (/ len ns) (+ i 0.5))))
    (setq out (cons (list (list x (- (/ wid -2.0) acl:*chair-gap*) 0.0) 0.0) out))
    (setq out (cons (list (list x (+ (/ wid 2.0) acl:*chair-gap*) 0.0) pi) out))
    (setq i (1+ i))
  )
  (setq i 0)
  (while (< i ne)
    (setq y (+ (/ wid -2.0) (* (/ wid ne) (+ i 0.5))))
    (setq out (cons (list (list (- (/ len -2.0) acl:*chair-gap*) y 0.0) (* 1.5 pi)) out))
    (setq out (cons (list (list (+ (/ len 2.0) acl:*chair-gap*) y 0.0) (* 0.5 pi)) out))
    (setq i (1+ i))
  )
  (reverse out)
)

(defun acl:table-name (len wid)
  (strcat "ACL_TCHAIR_" (itoa (acl:round len)) "x" (itoa (acl:round wid)))
)

;; "ACL_TCHAIR_1600x800" -> (1600.0 800.0)
(defun acl:table-size (name / s i)
  (setq s (substr name 12)
        i (vl-string-search "x" s)
  )
  (if i (list (atof (substr s 1 i)) (atof (substr s (+ i 2)))))
)

;; Define the table set block for this size if needed; return its name.
(defun acl:table-block (len wid / name hl hw)
  (setq len  (float (acl:round len))
        wid  (float (acl:round wid))
        name (acl:table-name len wid)
  )
  (if (not (tblsearch "BLOCK" name))
    (progn
      (acl:ensure-block "ACL_CHAIR")
      (setq hl (/ len 2.0) hw (/ wid 2.0))
      (entmake (list '(0 . "BLOCK") (cons 2 name) '(70 . 0) '(10 0.0 0.0 0.0) '(8 . "0")))
      (entmake
        (list '(0 . "LWPOLYLINE") '(100 . "AcDbEntity") '(8 . "0")
              '(100 . "AcDbPolyline") '(90 . 4) '(70 . 1)
              (list 10 (- hl) (- hw)) (list 10 hl (- hw))
              (list 10 hl hw) (list 10 (- hl) hw)
        )
      )
      (foreach seat (acl:seat-positions len wid)
        (entmake
          (list '(0 . "INSERT") '(8 . "0") '(2 . "ACL_CHAIR")
                (cons 10 (car seat))
                '(41 . 1.0) '(42 . 1.0) '(43 . 1.0)
                (cons 50 (cadr seat))
          )
        )
      )
      (entmake '((0 . "ENDBLK") (8 . "0")))
    )
  )
  name
)

;; Ask for a size, with defaults. Returns (len wid).
(defun acl:ask-size (len wid / v)
  (initget 6)
  (setq v (getdist (strcat "\nTable length <" (rtos len 2 0) ">: ")))
  (if v (setq len v))
  (initget 6)
  (setq v (getdist (strcat "\nTable width <" (rtos wid 2 0) ">: ")))
  (if v (setq wid v))
  (list (float (acl:round len)) (float (acl:round wid)))
)

(defun c:TCHAIRS (/ *error* pt sz a name)
  (setq *error* acl:error)
  (if (setq pt (getpoint "\nTable centre: "))
    (progn
      (setq sz (acl:ask-size acl:*tlen* acl:*twid*)
            acl:*tlen* (car sz)
            acl:*twid* (cadr sz)
      )
      (setq a (getangle pt "\nRotation <0>: "))
      (if (not a) (setq a 0.0))
      (acl:begin)
      (setq name (acl:table-block (car sz) (cadr sz)))
      (acl:insert name (trans pt 1 0) a 1.0 "A-FURN")
      (acl:end)
      (princ (strcat "\n" name ": "
                     (itoa (length (acl:seat-positions (car sz) (cadr sz))))
                     " chairs."))
    )
  )
  (princ)
)

(defun c:TCSIZE (/ *error* ss obj sz name)
  (setq *error* acl:error)
  (princ "\nSelect a table set made by TCHAIRS: ")
  (if (setq ss (ssget "_+.:E:S" '((0 . "INSERT") (2 . "ACL_TCHAIR_*"))))
    (progn
      (setq obj (vlax-ename->vla-object (ssname ss 0))
            sz  (acl:table-size (vla-get-Name obj))
      )
      (if (not sz) (setq sz (list acl:*tlen* acl:*twid*)))
      (setq sz (acl:ask-size (car sz) (cadr sz)))
      (acl:begin)
      (setq name (acl:table-block (car sz) (cadr sz)))
      (vla-put-Name obj name)
      (acl:end)
      (princ (strcat "\nNow " name ": "
                     (itoa (length (acl:seat-positions (car sz) (cadr sz))))
                     " chairs."))
    )
  )
  (princ)
)

;;; ---------------------------------------------------------------
;;; North arrows
;;; ---------------------------------------------------------------
(defun acl:north-name (st) (strcat "ACL_NORTH_0" (itoa st)))

(defun acl:ask-style (/ st)
  (initget 6)
  (setq st (getint (strcat "\nNorth arrow style 1-9 <" (itoa acl:*nstyle*) ">: ")))
  (cond
    ((not st) acl:*nstyle*)
    ((<= 1 st 9) (setq acl:*nstyle* st))
    (T (princ "\nThe style must be 1 to 9.") nil)
  )
)

(defun c:NARROW (/ *error* st pt a)
  (setq *error* acl:error)
  (if (and (setq st (acl:ask-style))
           (setq pt (getpoint "\nNorth arrow location: ")))
    (progn
      (setq a (getangle pt "\nPoint towards north <straight up>: "))
      (setq a (if a (- a (/ pi 2.0)) 0.0))
      (acl:begin)
      (acl:insert (acl:north-name st) (trans pt 1 0) a acl:*scale* "A-ANNO-SYMB")
      (acl:end)
    )
  )
  (princ)
)

(defun c:NSTYLE (/ *error* ss st i)
  (setq *error* acl:error)
  (princ "\nSelect north arrows: ")
  (if (and (setq ss (ssget '((0 . "INSERT") (2 . "ACL_NORTH_##"))))
           (setq st (acl:ask-style)))
    (progn
      (acl:begin)
      (acl:ensure-block (acl:north-name st))
      (setq i 0)
      (repeat (sslength ss)
        (vla-put-Name (vlax-ename->vla-object (ssname ss i)) (acl:north-name st))
        (setq i (1+ i))
      )
      (acl:end)
      (princ (strcat "\n" (itoa (sslength ss)) " north arrow(s) now style " (itoa st) "."))
    )
  )
  (princ)
)

;;; ---------------------------------------------------------------
;;; Settings and help
;;; ---------------------------------------------------------------
(defun c:ACLSCALE (/ v)
  (initget 6)
  (setq v (getreal (strcat "\nAnnotation scale 1:<" (rtos acl:*scale* 2 0) ">: ")))
  (if v (setq acl:*scale* v))
  (princ (strcat "\nSection markers and north arrows are drawn at 1:"
                 (rtos acl:*scale* 2 0) "."))
  (princ)
)

(defun c:ACLBLOCKS (/ n)
  (setq n 0)
  (foreach rec acl:*blockdata*
    (if (acl:ensure-block (car rec)) (setq n (1+ n)))
  )
  (princ (strcat "\n" (itoa n) " ACL blocks are defined in this drawing. Place them with INSERT."))
  (princ)
)

(defun c:ACLHELP ()
  (princ "\nAutoCAD Library (ACL) commands:")
  (princ "\n  SECMARK    section marker with cut line, any angle")
  (princ "\n  TCHAIRS    table and chairs; chair count follows the size")
  (princ "\n  TCSIZE     resize a table set")
  (princ "\n  NARROW     north arrow (9 styles)")
  (princ "\n  NSTYLE     change north arrow style")
  (princ (strcat "\n  ACLSCALE   symbol scale, now 1:" (rtos acl:*scale* 2 0)))
  (princ "\n  ACLBLOCKS  load all library blocks into this drawing")
  (princ)
)

(princ "\nAutoCAD Library loaded. Type ACLHELP for the commands.")
(princ)
