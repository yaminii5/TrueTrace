import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  Badge,
  Button,
  Callout,
  Card,
  DataTable,
  type TableColumn,
} from "../../components/ui";
import { apiRequest } from "../../lib/api";
import { formatMoney, formatUtcTimestamp } from "../../lib/format";
import { extractProblemFeedback, type FormFeedback } from "../../lib/formErrors";
import type { CategoryItem, PageResponse, ProductItem } from "../../lib/types";
import { useAuth } from "../auth/AuthContext";
import { PortalLayout } from "../portal/PortalLayout";

export function ManufacturerProductsPage() {
  const { me, notifyCompanySuspended } = useAuth();
  const role = me?.active_company?.role;
  const canEdit = role === "COMPANY_ADMIN" || role === "MANAGER";
  const canDelete = role === "COMPANY_ADMIN";

  const [categories, setCategories] = useState<CategoryItem[]>([]);
  const [products, setProducts] = useState<ProductItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [searchQ, setSearchQ] = useState("");
  const [filterCatId, setFilterCatId] = useState("");

  const [showForm, setShowForm] = useState(false);
  const [editing, setEditing] = useState<ProductItem | null>(null);
  const [categoryId, setCategoryId] = useState("");
  const [sku, setSku] = useState("");
  const [name, setName] = useState("");
  const [packSize, setPackSize] = useState("");
  const [mrp, setMrp] = useState("");
  const [helpline, setHelpline] = useState("");
  const [description, setDescription] = useState("");
  const [saving, setSaving] = useState(false);

  const [feedback, setFeedback] = useState<FormFeedback | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const loadCategories = useCallback(async () => {
    try {
      const res = await apiRequest<PageResponse<CategoryItem>>("/api/v1/categories?limit=100", {
        onCompanySuspended: notifyCompanySuspended,
      });
      setCategories(res.items);
      if (res.items[0] && !categoryId) {
        setCategoryId(res.items[0].id);
      }
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    }
  }, [categoryId, notifyCompanySuspended]);

  const loadProducts = useCallback(
    async (cursor?: string) => {
      setFeedback(null);
      const params = new URLSearchParams({ limit: "25" });
      if (searchQ.trim()) params.set("q", searchQ.trim());
      if (filterCatId) params.set("category_id", filterCatId);
      if (cursor) params.set("cursor", cursor);
      try {
        const res = await apiRequest<PageResponse<ProductItem>>(
          `/api/v1/products?${params.toString()}`,
          { onCompanySuspended: notifyCompanySuspended },
        );
        setProducts((prev) => (cursor ? [...prev, ...res.items] : res.items));
        setNextCursor(res.next_cursor);
      } catch (err) {
        setFeedback(extractProblemFeedback(err));
      }
    },
    [filterCatId, notifyCompanySuspended, searchQ],
  );

  useEffect(() => {
    void loadCategories();
  }, [loadCategories]);

  useEffect(() => {
    void loadProducts();
  }, [loadProducts]);

  function openCreateForm() {
    setEditing(null);
    setCategoryId(categories[0]?.id ?? "");
    setSku("");
    setName("");
    setPackSize("");
    setMrp("");
    setHelpline("");
    setDescription("");
    setShowForm(true);
    setFeedback(null);
  }

  function openEditForm(item: ProductItem) {
    setEditing(item);
    setCategoryId(item.category_id);
    setSku(item.sku);
    setName(item.name);
    setPackSize(item.pack_size ?? "");
    setMrp(item.mrp);
    setHelpline(item.consumer_helpline ?? "");
    setDescription(item.description ?? "");
    setShowForm(true);
    setFeedback(null);
  }

  async function handleSave(ev: FormEvent) {
    ev.preventDefault();
    setSaving(true);
    setFeedback(null);
    setSuccessMsg(null);
    const body = {
      category_id: categoryId,
      sku: sku.trim(),
      name: name.trim(),
      pack_size: packSize.trim() || null,
      mrp: mrp.trim(),
      consumer_helpline: helpline.trim() || null,
      description: description.trim() || null,
    };
    try {
      if (editing) {
        const updated = await apiRequest<ProductItem>(`/api/v1/products/${editing.id}`, {
          method: "PATCH",
          body,
          onCompanySuspended: notifyCompanySuspended,
        });
        setProducts((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
        setSuccessMsg(`Updated SKU "${updated.sku}".`);
      } else {
        const created = await apiRequest<ProductItem>("/api/v1/products", {
          method: "POST",
          body,
          onCompanySuspended: notifyCompanySuspended,
        });
        setSuccessMsg(`Created product SKU "${created.sku}".`);
        await loadProducts();
      }
      setShowForm(false);
      setEditing(null);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(item: ProductItem) {
    setFeedback(null);
    setSuccessMsg(null);
    try {
      await apiRequest<void>(`/api/v1/products/${item.id}`, {
        method: "DELETE",
        onCompanySuspended: notifyCompanySuspended,
      });
      setProducts((prev) => prev.filter((row) => row.id !== item.id));
      setSuccessMsg(`Deleted product "${item.sku}".`);
    } catch (err) {
      setFeedback(extractProblemFeedback(err));
    }
  }

  const columns: TableColumn<ProductItem>[] = [
    {
      key: "sku",
      header: "SKU / Product",
      render: (row) => (
        <div>
          <strong>{row.name}</strong>
          <div className="mono muted" style={{ fontSize: 11 }}>
            {row.sku}
          </div>
        </div>
      ),
    },
    {
      key: "category",
      header: "Category",
      render: (row) => <Badge tone="info">{row.category_name}</Badge>,
    },
    {
      key: "pack",
      header: "Pack Size",
      render: (row) => row.pack_size ?? "—",
    },
    {
      key: "mrp",
      header: "MRP",
      render: (row) => <span className="mono">{formatMoney(row.mrp)}</span>,
    },
    {
      key: "created",
      header: "Created",
      render: (row) => formatUtcTimestamp(row.created_at),
    },
    {
      key: "actions",
      header: "Actions",
      render: (row) => (
        <div className="row-actions">
          <Link to={`/manufacturer/batches?product_id=${row.id}`} className="btn btn-line btn-sm">
            Batches
          </Link>
          {canEdit && (
            <Button variant="line" size="sm" onClick={() => openEditForm(row)}>
              Edit
            </Button>
          )}
          {canDelete && (
            <Button variant="danger" size="sm" onClick={() => void handleDelete(row)}>
              Delete
            </Button>
          )}
        </div>
      ),
    },
  ];

  return (
    <PortalLayout title="Product Catalog" crumb="Manufacturer / Products">
      <div className="page-head">
        <div>
          <h1>Product Catalog (SKUs)</h1>
          <p>
            Manage brand SKUs, categories, MRP, and consumer verification metadata. Products with
            existing batches are protected from deletion.
          </p>
        </div>
        {canEdit && (
          <Button
            variant="pri"
            onClick={() => (showForm ? setShowForm(false) : openCreateForm())}
          >
            {showForm ? "Close Form" : "+ Add Product"}
          </Button>
        )}
      </div>

      {feedback && (
        <Callout title="Product Error" tone="bad">
          <p>{feedback.banner}</p>
        </Callout>
      )}
      {successMsg && (
        <Callout title="Saved" tone="ok">
          <p>{successMsg}</p>
        </Callout>
      )}

      {showForm && canEdit && (
        <Card className="mb-16">
          <h3>{editing ? `Edit Product — ${editing.sku}` : "Create Product SKU"}</h3>
          <form onSubmit={handleSave}>
            <div className="form-grid">
              <div className={`field ${feedback?.fields.category_id ? "has-error" : ""}`}>
                <label htmlFor="prd-category">
                  Category <span className="req">*</span>
                </label>
                <select
                  id="prd-category"
                  value={categoryId}
                  onChange={(e) => setCategoryId(e.target.value)}
                  required
                >
                  <option value="">Select Category...</option>
                  {categories.map((cat) => (
                    <option key={cat.id} value={cat.id}>
                      {cat.name}
                    </option>
                  ))}
                </select>
                {feedback?.fields.category_id && (
                  <span className="field-error">{feedback.fields.category_id}</span>
                )}
              </div>
              <div className={`field ${feedback?.fields.sku ? "has-error" : ""}`}>
                <label htmlFor="prd-sku">
                  SKU Code <span className="req">*</span>
                </label>
                <input
                  id="prd-sku"
                  value={sku}
                  onChange={(e) => setSku(e.target.value)}
                  placeholder="APEX-5W30-4L"
                  required
                />
                {feedback?.fields.sku && <span className="field-error">{feedback.fields.sku}</span>}
              </div>
              <div className={`field ${feedback?.fields.name ? "has-error" : ""}`}>
                <label htmlFor="prd-name">
                  Product Name <span className="req">*</span>
                </label>
                <input
                  id="prd-name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Apex Synth 5W-30 Engine Oil"
                  required
                />
                {feedback?.fields.name && (
                  <span className="field-error">{feedback.fields.name}</span>
                )}
              </div>
              <div className="field">
                <label htmlFor="prd-pack">Pack Size</label>
                <input
                  id="prd-pack"
                  value={packSize}
                  onChange={(e) => setPackSize(e.target.value)}
                  placeholder="4 Litres"
                />
              </div>
              <div className={`field ${feedback?.fields.mrp ? "has-error" : ""}`}>
                <label htmlFor="prd-mrp">
                  MRP (INR) <span className="req">*</span>
                </label>
                <input
                  id="prd-mrp"
                  type="number"
                  step="0.01"
                  min="0"
                  value={mrp}
                  onChange={(e) => setMrp(e.target.value)}
                  placeholder="1850.00"
                  required
                />
                {feedback?.fields.mrp && <span className="field-error">{feedback.fields.mrp}</span>}
              </div>
              <div className="field">
                <label htmlFor="prd-helpline">Consumer Helpline</label>
                <input
                  id="prd-helpline"
                  value={helpline}
                  onChange={(e) => setHelpline(e.target.value)}
                  placeholder="1800-102-5555"
                />
              </div>
              <div className="field full">
                <label htmlFor="prd-desc">Description</label>
                <textarea
                  id="prd-desc"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  rows={2}
                />
              </div>
            </div>
            <div className="row-actions">
              <Button type="submit" variant="pri" disabled={saving}>
                {saving ? "Saving..." : editing ? "Save Changes" : "Create Product"}
              </Button>
              <Button variant="line" onClick={() => setShowForm(false)}>
                Cancel
              </Button>
            </div>
          </form>
        </Card>
      )}

      <Card flush>
        <div className="card-body">
          <div className="filter-bar">
            <div className="field">
              <label htmlFor="prd-flt-q">Search SKU / Name</label>
              <input
                id="prd-flt-q"
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                placeholder="Search..."
              />
            </div>
            <div className="field">
              <label htmlFor="prd-flt-cat">Category</label>
              <select
                id="prd-flt-cat"
                value={filterCatId}
                onChange={(e) => setFilterCatId(e.target.value)}
              >
                <option value="">All Categories</option>
                {categories.map((cat) => (
                  <option key={cat.id} value={cat.id}>
                    {cat.name}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>
        <DataTable
          columns={columns}
          rows={products}
          rowKey={(row) => row.id}
          nextCursor={nextCursor}
          onLoadMore={(c) => void loadProducts(c)}
          emptyText="No products registered yet."
        />
      </Card>
    </PortalLayout>
  );
}
