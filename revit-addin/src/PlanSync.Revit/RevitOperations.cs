using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using PlanSync.Bridge.Geometry;
using PlanSync.Bridge.Protocol;

namespace PlanSync.Revit
{
    /// <summary>The Revit API work behind each request. Every method runs on Revit's main thread.</summary>
    internal sealed class RevitOperations
    {
        private readonly FileLog _log;

        // Views made through the bridge in this Revit session, keyed by document so Undo can only remove those.
        private readonly Dictionary<long, string> _createdViews = new Dictionary<long, string>();

        public RevitOperations(FileLog log) { _log = log; }

        public static BridgeStatus ReadStatus(UIApplication uiapp)
        {
            var status = new BridgeStatus { Revit = uiapp.Application.SubVersionNumber };
            var doc = uiapp.ActiveUIDocument?.Document;
            if (doc == null || doc.IsFamilyDocument) return status;
            status.State = BridgeStatus.Connected;
            status.Document = DocumentName(doc);
            status.ReadOnly = doc.IsReadOnly;
            return status;
        }

        public CreateViewResult CreateView(UIApplication uiapp, CreateViewRequest r)
        {
            var doc = ActiveProject(uiapp);
            if (doc.IsReadOnly) throw new BridgeException(ErrorCodes.ReadOnly, "The open project is read-only.");
            if (doc.IsModifiable) throw new BridgeException(ErrorCodes.Busy, "Revit is in the middle of another change. Finish it and try again.");

            var viewType = new FilteredElementCollector(doc)
                .OfClass(typeof(ViewFamilyType))
                .Cast<ViewFamilyType>()
                .FirstOrDefault(t => t.ViewFamily == ViewFamily.ThreeDimensional)
                ?? throw new BridgeException(ErrorCodes.ViewTypeMissing, "This project has no 3D view type.");

            var existingNames = new FilteredElementCollector(doc).OfClass(typeof(View)).Cast<View>().Select(v => v.Name).ToList();
            var name = ViewNaming.Next(r.Prefix, r.DateCode, existingNames);
            var result = new CreateViewResult { ViewName = name };

            // Browser coordinates → Revit internal coordinates.
            var toInternal = r.Basis == CoordinateBasis.Shared ? SharedToInternal(doc, result.Warnings) : Transform.Identity;
            var eye = toInternal.OfPoint(Xyz(r.EyeFeet));
            var forward = toInternal.OfVector(Xyz(r.Forward)).Normalize();
            var up = toInternal.OfVector(Xyz(r.Up)).Normalize();

            View3D? template = null;
            if (r.ViewTemplate != null)
            {
                template = new FilteredElementCollector(doc).OfClass(typeof(View3D)).Cast<View3D>()
                    .FirstOrDefault(v => v.IsTemplate && string.Equals(v.Name, r.ViewTemplate, StringComparison.OrdinalIgnoreCase));
                if (template == null) result.Warnings.Add($"No 3D view template named '{r.ViewTemplate}' was found, so none was applied.");
            }

            using (var tx = new Transaction(doc, "PlanSync: create 3D view " + name))
            {
                tx.Start();
                var view = View3D.CreatePerspective(doc, viewType.Id);
                view.SetOrientation(new ViewOrientation3D(eye, up, forward));
                view.Name = name;

                if (template != null) view.ViewTemplateId = template.Id;

                // A new perspective view clips far geometry by default; turn that off so the whole model shows.
                var farClip = view.get_Parameter(BuiltInParameter.VIEWER_BOUND_ACTIVE_FAR);
                if (farClip != null && !farClip.IsReadOnly) farClip.Set(0);

                if (r.SectionMinFeet.HasValue && r.SectionMaxFeet.HasValue)
                {
                    var box = new BoundingBoxXYZ
                    {
                        Min = Xyz(r.SectionMinFeet.Value),
                        Max = Xyz(r.SectionMaxFeet.Value),
                        Transform = toInternal,
                    };
                    view.SetSectionBox(box);
                    view.IsSectionBoxActive = true;
                }

                var status = tx.Commit();
                if (status != TransactionStatus.Committed)
                    throw new BridgeException(ErrorCodes.TransactionFailed, $"Revit did not save the new view ({status}).");

                result.ViewId = view.Id.Value;
            }

            result.Warnings.Add($"Field of view: Revit's default perspective framing was kept (the browser used {r.HorizontalFovDeg:0}°). Use Size Crop in Revit to adjust it.");
            _createdViews[result.ViewId] = DocKey(doc);
            _log.Write($"Created {name} (id {result.ViewId}) in {DocumentName(doc)}; eye {r.EyeFeet} ft");
            return result;
        }

        public OpenViewResult OpenView(UIApplication uiapp, long viewId)
        {
            var uidoc = uiapp.ActiveUIDocument ?? throw new BridgeException(ErrorCodes.NoDocument, "Open a project in Revit first.");
            var view = FindView(uidoc.Document, viewId);
            uidoc.RequestViewChange(view);
            var fg = Foreground.Bring(uiapp.MainWindowHandle);
            return new OpenViewResult { ViewName = view.Name, Foreground = fg };
        }

        public void DeleteView(UIApplication uiapp, long viewId)
        {
            var doc = ActiveProject(uiapp);
            if (!_createdViews.TryGetValue(viewId, out var key) || key != DocKey(doc))
                throw new BridgeException(ErrorCodes.NotCreatedByBridge, "Only views made by PlanSync in this Revit session can be deleted from the browser.");
            if (doc.IsReadOnly) throw new BridgeException(ErrorCodes.ReadOnly, "The open project is read-only.");

            var view = FindView(doc, viewId);
            var uidoc = uiapp.ActiveUIDocument!;
            if (uidoc.ActiveView?.Id == view.Id)
                throw new BridgeException(ErrorCodes.Busy, $"'{view.Name}' is the active view in Revit. Switch to another view and try again.");

            using (var tx = new Transaction(doc, "PlanSync: delete 3D view " + view.Name))
            {
                tx.Start();
                doc.Delete(view.Id);
                if (tx.Commit() != TransactionStatus.Committed)
                    throw new BridgeException(ErrorCodes.TransactionFailed, "Revit did not delete the view.");
            }
            _createdViews.Remove(viewId);
            _log.Write($"Deleted view id {viewId}");
        }

        private static Document ActiveProject(UIApplication uiapp)
        {
            var doc = uiapp.ActiveUIDocument?.Document;
            if (doc == null || doc.IsFamilyDocument) throw new BridgeException(ErrorCodes.NoDocument, "Open a project in Revit first.");
            return doc;
        }

        private static View FindView(Document doc, long viewId)
        {
            if (doc.GetElement(new ElementId(viewId)) is View v && !v.IsTemplate) return v;
            throw new BridgeException(ErrorCodes.NotFound, $"View {viewId} is not in the active project. Switch to the project that holds it.");
        }

        /// <summary>
        /// Transform from shared (survey) coordinates to internal coordinates. Revit's documentation is
        /// ambiguous about the direction of GetTotalTransform, so it is checked against the survey point,
        /// whose position is known in both systems.
        /// </summary>
        private static Transform SharedToInternal(Document doc, List<string> warnings)
        {
            var total = doc.ActiveProjectLocation.GetTotalTransform();
            var survey = BasePoint.GetSurveyPoint(doc);
            if (survey == null) return total;
            var inInternal = survey.Position;
            var inShared = survey.SharedPosition;
            if (total.OfPoint(inShared).IsAlmostEqualTo(inInternal, 1e-6)) return total;
            if (total.Inverse.OfPoint(inShared).IsAlmostEqualTo(inInternal, 1e-6)) return total.Inverse;
            warnings.Add("Could not confirm the shared-coordinates transform from the survey point; check the camera position.");
            return total;
        }

        private static XYZ Xyz(Vec3 v) => new XYZ(v.X, v.Y, v.Z);

        private static string DocKey(Document doc) => string.IsNullOrEmpty(doc.PathName) ? doc.Title : doc.PathName;

        private static string DocumentName(Document doc) =>
            string.IsNullOrEmpty(doc.PathName) ? doc.Title : Path.GetFileName(doc.PathName);
    }
}
