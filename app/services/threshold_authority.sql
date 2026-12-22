SELECT jsonb_build_object(
 'user', (SELECT jsonb_build_object('id',id,'role',role,'status',status) FROM users WHERE id=CAST($2 AS bigint)),
 'account', (SELECT jsonb_build_object('id',id,'user_id',user_id,'status',status,'version',token_version) FROM produksi_akun WHERE id=CAST($3 AS bigint) AND user_id=CAST($2 AS bigint)),
 'company', (SELECT jsonb_build_object('id',id,'active',aktif) FROM hmu_companies WHERE id=CAST($1 AS bigint)),
 'products', COALESCE((SELECT jsonb_agg(jsonb_build_object('code',produk,'active',aktif,'legacy',warisan) ORDER BY produk) FROM hmu_company_products WHERE company_id=CAST($1 AS bigint)),'[]'::jsonb),
 'memberships',COALESCE((SELECT jsonb_agg(jsonb_build_object('id',id,'company',company_id,'role',peran,'active',aktif) ORDER BY company_id,id) FROM hmu_company_memberships WHERE user_id=CAST($2 AS bigint)),'[]'::jsonb),
 'grant', (SELECT jsonb_build_object('role',peran,'active',aktif) FROM hmu_member_products WHERE company_id=CAST($1 AS bigint) AND user_id=CAST($2 AS bigint) AND produk='padiflow'),
 'integration', (SELECT jsonb_build_object('active',aktif) FROM hmu_company_integrations WHERE company_id=CAST($1 AS bigint) AND kode='padiflow_teraflow'),
 'fence', (SELECT nilai FROM setelan_pabrik WHERE kunci='ruang_data_perusahaan')
)::text AS authority_facts
